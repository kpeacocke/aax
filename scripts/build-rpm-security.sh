#!/usr/bin/env bash
set -euo pipefail
output="${1:?An output directory is required}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base_image="${RPM_BUILD_BASE_IMAGE:-awx-ee:os-patched}"
context="$root/images/rpm-security"
packages="$(jq -er 'keys[]' "$context/sources.json")"
mkdir -p "$output/packages" "$output/rpms" "$output/logs"
cp "$context/Dockerfile" "$output/Artifacts.Dockerfile"
printf '\nCOPY --from=builder /build/source.src.rpm /signed-source.src.rpm\n' \
    >> "$output/Artifacts.Dockerfile"
build_logged() {
    local log="$1"
    shift
    echo "Building RPM security stage; full log: $log"
    if docker build --progress=plain "$@" > "$log" 2>&1; then
        tail -n 10 "$log"
    else
        local result=$?
        tail -n 100 "$log" >&2
        return "$result"
    fi
}
# Export artifacts through the daemon image store instead of BuildKit's local
# exporter, whose long-lived client session expires during slow package builds.
extract_artifacts() {
    local image="$1"
    local destination="${2:?}"
    local container
    container="$(docker create "$image" unused)"
    docker cp "$container:/." "$destination"
    docker rm "$container" >/dev/null
    # Drop the runtime stubs Docker injects into every created container.
    rm -rf -- "${destination:?}/.dockerenv" "${destination:?}/dev" "${destination:?}/proc" \
        "${destination:?}/sys" "$destination/etc/hostname" "$destination/etc/hosts" \
        "$destination/etc/resolv.conf"
    rmdir -- "$destination/etc" 2>/dev/null || true
}
build_package() {
    local package="$1"
    local image="aax/rpm-artifacts:$package"
    local destination="$output/packages/$package"
    local staging="$output/packages/.${package}.staging"
    build_logged "$output/logs/$package.log" -f "$output/Artifacts.Dockerfile" \
        --build-arg BASE_IMAGE="$base_image" \
        --build-arg GO_IMAGE=aax/go-security:devel --build-arg GO_ROOT=/go \
        --build-arg PACKAGE="$package" \
        -t "$image" "$context"
    rm -rf -- "$staging"
    mkdir -p -- "$staging"
    extract_artifacts "$image" "$staging"
    docker rmi "$image" >/dev/null
    test -s "$staging/signed-source.src.rpm"
    rm -rf -- "$destination"
    mv -- "$staging" "$destination"
    cp "$destination/rpms/"*.rpm "$output/rpms/"
}
build_logged "$output/logs/bootstrap.log" \
    --target builder-base --build-arg BASE_IMAGE="$base_image" \
    -t aax/rpm-builder:bootstrap "$context"
build_logged "$output/logs/compiler.log" -f "$context/Go.Dockerfile" \
    --build-arg BASE_IMAGE=aax/rpm-builder:bootstrap \
    -t aax/go-security:devel "$context"
if [[ "${RPM_RETAIN_COMPILER:-false}" == true ]]; then
    docker tag aax/go-security:devel go-security:devel
    bash "$root/scripts/bundle-candidate.sh" push go-security tools
fi
while IFS= read -r package; do
    build_package "$package"
done <<< "$packages"
cp "$context/install.sh" "$output/install.sh"
