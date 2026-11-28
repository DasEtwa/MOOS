#!/bin/sh
# Build the verified upstream sandbox only in the disposable Ubuntu CI runner.
# These jobs do not use SELinux label options; this is not a general Host build.
set -eu

work_dir=$(mktemp -d "${RUNNER_TEMP:?}/moos-bubblewrap.XXXXXX")
archive="$work_dir/bubblewrap-0.13.1.tar.xz"
curl -fsSL --retry 3 -o "$archive" \
    https://github.com/containers/bubblewrap/releases/download/v0.13.1/bubblewrap-0.13.1.tar.xz
printf '%s  %s\n' \
    0e85c8702248b8dd64144f594147553650cdd0e4c951690345faace79c217c4d \
    "$archive" | sha256sum -c -
tar -xJf "$archive" -C "$work_dir"
meson setup "$work_dir/build" "$work_dir/bubblewrap-0.13.1" \
    -Dman=disabled -Dbash_completion=disabled -Dzsh_completion=disabled \
    -Dtests=false -Dselinux=disabled
ninja -C "$work_dir/build"
"$work_dir/build/bwrap" --version
printf '%s\n' "$work_dir/build" >> "${GITHUB_PATH:?}"
