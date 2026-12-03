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
is_retryable_local_export_timeout() {
    local log="$1"
    local final_line
    final_line="$(awk 'NF { final_line=$0 } END { print final_line }' "$log")"
    [[ "$final_line" =~ ^ERROR:\ failed\ to\ build:\ failed\ to\ solve:\ DeadlineExceeded:\ no\ active\ session\ for\ [[:alnum:]]+:\ context\ deadline\ exceeded$ ]] &&
        grep -Fq '> exporting to client directory:' "$log"
}
build_package() {
    local package="$1"
    local destination="$output/packages/$package"
    local attempt=1
    while (( attempt <= 2 )); do
        local attempt_destination="$output/packages/.${package}.attempt${attempt}"
        local log="$output/logs/$package.log"
        if (( attempt > 1 )); then
            log="$output/logs/$package.retry${attempt}.log"
        fi
        rm -rf -- "$attempt_destination"
        if build_logged "$log" -f "$output/Artifacts.Dockerfile" \
            --build-arg BASE_IMAGE="$base_image" \
            --build-arg GO_IMAGE=aax/go-security:devel --build-arg GO_ROOT=/go \
            --build-arg PACKAGE="$package" \
            --output "type=local,dest=$attempt_destination" "$context"; then
            test -s "$attempt_destination/signed-source.src.rpm"
            rm -rf -- "$destination"
            mv -- "$attempt_destination" "$destination"
            cp "$destination/rpms/"*.rpm "$output/rpms/"
            return
        else
            local result=$?
            rm -rf -- "$attempt_destination"
            if (( attempt == 1 )) &&
                is_retryable_local_export_timeout "$log"; then
                echo "BuildKit output session expired for $package; retrying once."
                sleep 5
                attempt=$((attempt + 1))
                continue
            fi
            return "$result"
        fi
    done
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
