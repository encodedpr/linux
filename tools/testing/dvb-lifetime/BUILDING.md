# Offline AArch64 compile reproduction

The final revision passed eight incremental compile/link stages, 35 module
ABI checks, all 80 exact-helper model scenarios and five strict style checks.
`VALIDATION.json` records the hashes and boundaries; the three resolved final
configurations are included in `configs/`. Commands below reproduce final
configuration checks, not deployment. The recorded build reused same-source,
configuration and toolchain output caches after restoring all six affected
source inputs with fresh mtimes before the baseline rebuild. A clean-from-empty
full build is not claimed.

Use a Linux x86_64 build host, the exact Linux comparison commit
`b3b75d4f18c4fe2f2be3cb718095483d46330808`, and all five patches in
`review-series/series` order. Before compiling, verify patch checksums from
`review-series/MANIFEST.json` and final affected-source hashes from its last
entry. The final `dvb_frontend.c` SHA-256 must be
`1416e75ba13ca55487354d7166420ae67e7ad50b1778f8463f7a5c86c946ed81`.

The kernel cross-toolchain is `aarch64-linux-gnu-` with GCC 12.2.0. The native
compiler used by the userspace models is a separate tool; do not use the
AArch64 cross-compiler for the model executables. `Dockerfile.build` records
the pinned Debian base-image digest and required packages. Its package
repositories are not snapshot-pinned, so rebuilding that image later may
resolve different package versions. Retain and verify the actual image ID
and `aarch64-linux-gnu-gcc --version` before calling a build reproduced.
Image preparation can require network access; the compile commands below
use an already available image and disable container networking.

Allocate up to 8 CPUs and 8 GiB memory to the build container. Keep the
source, output trees, container temporary directory and host temporary
directory on disk-backed storage. Check the effective filesystem with
`findmnt -T` for each location, including the host directory bind-mounted
over `/tmp`. Do not use tmpfs, `/dev/shm` or memory-backed `/tmp`. Start with
at least 45 GiB free and preserve at least a 30 GiB free-space reserve;
allow more space for clean full builds or additional retained artifacts.

Use this workspace layout, with absolute paths in the commands below:

```text
workspace/
  linux/                         exact base plus the five patches
  configs/
    modules-features-on.config   resolved build configuration
    modules-features-off.config  resolved build configuration
    builtin-no-modules.config    resolved build configuration
  out-modules-features-on/
  out-modules-features-off/
  out-builtin-no-modules/
  tmp-container/
  tmp-host/
```

The module configurations exercise the media drivers as modules with
`COMPAT` and `MEDIA_CONTROLLER_DVB` enabled/disabled. `MEDIA_ATTACH` follows
the hidden `MODULES` default and stays enabled in both module configurations.
The builtin configuration disables `MODULES`, and therefore `MEDIA_ATTACH`,
while linking the affected drivers into `vmlinux`. Inspect the resolved
configuration after `olddefconfig`; requested symbols alone do not establish
coverage.

Using the three included resolved configs, create only the new output and
temporary directories you own. Select an already available build image:

```sh
set -eu
BUILD_WORKSPACE=/absolute/path/to/workspace
BUILD_IMAGE=sha256:15860e1df513d4ae3596e1643e68a812ae3577e168ecb9cec1b67685c4b707c3
export TMPDIR="$BUILD_WORKSPACE/tmp-host"
```

For each module configuration, copy the resolved config into its output
directory and compile offline with `W=1`:

```sh
for CONFIG_NAME in modules-features-on modules-features-off
do
  cp "$BUILD_WORKSPACE/configs/$CONFIG_NAME.config" \
    "$BUILD_WORKSPACE/out-$CONFIG_NAME/.config"
  docker run --rm --network none --read-only --cpus 8 --memory 8g \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$BUILD_WORKSPACE,dst=/work" \
    --mount "type=bind,src=$BUILD_WORKSPACE/tmp-container,dst=/tmp" \
    -e TMPDIR=/tmp -e TMP=/tmp -e TEMP=/tmp \
    -w /work/linux "$BUILD_IMAGE" \
    make -j8 "O=/work/out-$CONFIG_NAME" ARCH=arm64 \
      CROSS_COMPILE=aarch64-linux-gnu- W=1 olddefconfig
  docker run --rm --network none --read-only --cpus 8 --memory 8g \
    --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$BUILD_WORKSPACE,dst=/work" \
    --mount "type=bind,src=$BUILD_WORKSPACE/tmp-container,dst=/tmp" \
    -e TMPDIR=/tmp -e TMP=/tmp -e TEMP=/tmp \
    -w /work/linux "$BUILD_IMAGE" \
    make -j8 "O=/work/out-$CONFIG_NAME" ARCH=arm64 \
      CROSS_COMPILE=aarch64-linux-gnu- W=1 vmlinux modules
done
```

The builtin configuration has no module target:

```sh
cp "$BUILD_WORKSPACE/configs/builtin-no-modules.config" \
  "$BUILD_WORKSPACE/out-builtin-no-modules/.config"
docker run --rm --network none --read-only --cpus 8 --memory 8g \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$BUILD_WORKSPACE,dst=/work" \
  --mount "type=bind,src=$BUILD_WORKSPACE/tmp-container,dst=/tmp" \
  -e TMPDIR=/tmp -e TMP=/tmp -e TEMP=/tmp \
  -w /work/linux "$BUILD_IMAGE" \
  make -j8 O=/work/out-builtin-no-modules ARCH=arm64 \
    CROSS_COMPILE=aarch64-linux-gnu- W=1 olddefconfig
docker run --rm --network none --read-only --cpus 8 --memory 8g \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,src=$BUILD_WORKSPACE,dst=/work" \
  --mount "type=bind,src=$BUILD_WORKSPACE/tmp-container,dst=/tmp" \
  -e TMPDIR=/tmp -e TMP=/tmp -e TEMP=/tmp \
  -w /work/linux "$BUILD_IMAGE" \
  make -j8 O=/work/out-builtin-no-modules ARCH=arm64 \
    CROSS_COMPILE=aarch64-linux-gnu- W=1 vmlinux
```

Retain command exit codes, logs, resolved configs, compiler/image identities,
final affected-source hashes and output hashes. Inspect diagnostics against
the matching baseline and verify AArch64 ELF identities and expected module
imports/exports. A successful final-config build is narrower than a baseline
plus every-intermediate-patch build and must be reported with that boundary.

Run the 80-scenario captured-source package separately against this exact
final tree, following the root README. Compile artifacts and model passes do
not establish real task scheduling, physical USB disconnect safety, module
unload, shutdown completion, RF reception or A/V streaming. No hardware
validation is performed by these commands; nothing is loaded or installed.
