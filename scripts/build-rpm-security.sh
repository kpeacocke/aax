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
    local started=$SECONDS
    echo "Starting RPM security stage at $(date -u +%FT%TZ); full log: $log"
    if docker build --progress=plain "$@" 2>&1 | tee "$log"; then
        echo "Completed RPM security stage in $((SECONDS - started))s; full log: $log"
    else
        local result=$?
        echo "RPM security stage failed after $((SECONDS - started))s (exit $result); full log: $log" >&2
        return "$result"
    fi
}
# Export artifacts through the daemon image store instead of BuildKit's local
# exporter, whose long-lived client session expires during slow package builds.
extract_artifacts() {
    local image="$1"
    local destination="${2:?}"
    local container
    container="$(docker create "$image" unused)" || return
    local result=0
    docker cp "$container:/." "$destination" || result=$?
    docker rm "$container" >/dev/null || {
        local cleanup_result=$?
        echo "Failed to remove artifact container $container" >&2
        (( result != 0 )) || result=$cleanup_result
    }
    (( result == 0 )) || return "$result"
    # Drop the runtime stubs Docker injects into every created container.
    rm -rf -- "${destination:?}/.dockerenv" "${destination:?}/dev" "${destination:?}/proc" \
        "${destination:?}/sys" "$destination/etc/hostname" "$destination/etc/hosts" \
        "$destination/etc/resolv.conf" || return
    rmdir -- "$destination/etc" 2>/dev/null || true
}
promote_artifacts() {
    local image="$1"
    local staging="$2"
    local destination="$3"
    rm -rf -- "$staging" || return
    mkdir -p -- "$staging" || return
    extract_artifacts "$image" "$staging" || return
    test -s "$staging/signed-source.src.rpm" || {
        echo "Missing signed source RPM in $staging" >&2
        return 1
    }
    rm -rf -- "$destination" || return
    mv -- "$staging" "$destination" || return
    cp "$destination/rpms/"*.rpm "$output/rpms/" || return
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
    local result=0
    promote_artifacts "$image" "$staging" "$destination" || result=$?
    docker rmi "$image" >/dev/null || {
        local cleanup_result=$?
        echo "Failed to remove artifact image $image" >&2
        (( result != 0 )) || result=$cleanup_result
    }
    rm -rf -- "$staging" || {
        local cleanup_result=$?
        echo "Failed to remove artifact staging directory $staging" >&2
        (( result != 0 )) || result=$cleanup_result
    }
    return "$result"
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
