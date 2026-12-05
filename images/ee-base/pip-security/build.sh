#!/bin/sh
set -eu
git init
git remote add origin https://github.com/pypa/pip.git
git fetch --depth 1 origin 191854fba83d1c69534f974564af85632372d995
git checkout --detach FETCH_HEAD
cp /patches/requirements-vendor.txt src/pip/_vendor/vendor.txt
git apply /patches/importlib-only.patch
rm tools/vendoring/patches/pkg_resources.patch src/pip/_internal/metadata/pkg_resources.py
sed -i 's/__version__ = "26.3"/__version__ = "26.3+aax.3"/' src/pip/__init__.py
grep -q '__version__ = "26.3+aax.3"' src/pip/__init__.py
python -m pip install --no-cache-dir pip==26.3 'vendoring~=1.4.0' build
vendoring sync -v
python -m pip install --no-cache-dir --group test
PYTHONPATH=src python -W error -c 'from pip._vendor import msgpack, urllib3; from pip._internal.metadata import select_backend; assert select_backend().NAME == "importlib"'
cp /patches/test_importlib_only.py tests/unit/test_aax_importlib_only.py
python /patches/update-index-fixture.py tests/unit/test_req.py
PYTHONPATH=src python -m pytest -q tests/unit/test_aax_importlib_only.py
PYTHONPATH=src python -m pytest -q tests/unit/test_packaging.py tests/unit/test_req.py
python -m build --wheel --outdir /wheels
