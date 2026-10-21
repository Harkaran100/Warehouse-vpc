# syntax=docker/dockerfile:1.7

FROM ghcr.io/astral-sh/uv@sha256:f6edac8c6d516a01a5387a8655c97481e0db46dd0a62ab62f41e5b2294376f6e AS uv
FROM pytorch/pytorch@sha256:db80a41f8428644cebcb3d75b0b62df334ab6c0e75785951eb25f48bfbd42407

ARG WAREHOUSE_VPC_REPOSITORY_COMMIT
RUN test "${#WAREHOUSE_VPC_REPOSITORY_COMMIT}" = 40 \
    && ! printf '%s' "$WAREHOUSE_VPC_REPOSITORY_COMMIT" | grep -q '[^0-9a-f]'
LABEL org.opencontainers.image.revision=$WAREHOUSE_VPC_REPOSITORY_COMMIT

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp/warehouse-vpc-runtime/home \
    MPLCONFIGDIR=/tmp/warehouse-vpc-runtime/matplotlib \
    SM_MODEL_DIR=/opt/ml/model \
    SM_OUTPUT_DIR=/opt/ml/output/data \
    TMPDIR=/tmp/warehouse-vpc-runtime/tmp \
    TORCH_HOME=/tmp/warehouse-vpc-runtime/torch \
    UV_CACHE_DIR=/tmp/uv-cache \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    XDG_CACHE_HOME=/tmp/warehouse-vpc-runtime/xdg-cache \
    XDG_CONFIG_HOME=/tmp/warehouse-vpc-runtime/xdg-config \
    YOLO_CONFIG_DIR=/tmp/warehouse-vpc-runtime/yolo \
    YOLO_OFFLINE=true

COPY --from=uv /uv /uvx /usr/local/bin/

WORKDIR /opt/warehouse-vpc
COPY pyproject.toml uv.lock ./
RUN uv venv --system-site-packages --python /usr/bin/python .venv \
    && uv export --quiet --frozen --no-dev --extra cuda --no-emit-project --format requirements-txt \
        --no-emit-package opencv-python \
        --no-emit-package torch \
        --no-emit-package torchvision \
        --no-emit-package triton \
        --no-emit-package nvidia-cublas \
        --no-emit-package nvidia-cuda-cupti \
        --no-emit-package nvidia-cuda-nvrtc \
        --no-emit-package nvidia-cuda-runtime \
        --no-emit-package nvidia-cudnn-cu13 \
        --no-emit-package nvidia-cufft \
        --no-emit-package nvidia-cufile \
        --no-emit-package nvidia-curand \
        --no-emit-package nvidia-cusolver \
        --no-emit-package nvidia-cusparse \
        --no-emit-package nvidia-cusparselt-cu13 \
        --no-emit-package nvidia-nccl-cu13 \
        --no-emit-package nvidia-nvshmem-cu13 \
        --no-emit-package nvidia-nvtx \
        --output-file /tmp/requirements.txt \
    && uv pip install --python .venv/bin/python --no-deps --require-hashes --reinstall-package pillow --requirement /tmp/requirements.txt \
    && uv pip uninstall --python /usr/bin/python --break-system-packages certifi pillow pyjwt urllib3 uv \
    && rm -f /tmp/requirements.txt /usr/local/bin/uv /usr/local/bin/uvx \
    && rm -rf /tmp/uv-cache \
    && test "$(.venv/bin/python -c 'import platform; print(platform.python_version())')" = "3.12.3" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.__version__.split("+", 1)[0])')" = "2.13.0" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.version.cuda)')" = "13.0" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("ultralytics"))')" = "8.4.114" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("certifi"))')" = "2026.10.19" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("pillow"))')" = "13.0.0"

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install --yes --no-install-recommends --only-upgrade \
        bsdutils=1:2.39.3-9ubuntu6.6 \
        coreutils=9.4-3ubuntu6.3 \
        gzip=1.12-1ubuntu3.2 \
        libattr1=1:2.5.2-1ubuntu0.1 \
        libblkid1=2.39.3-9ubuntu6.6 \
        libc-bin=2.39-0ubuntu8.9 \
        libc6=2.39-0ubuntu8.9 \
        libexpat1=2.6.1-2ubuntu0.6 \
        libmount1=2.39.3-9ubuntu6.6 \
        libpython3.12-minimal=3.12.3-1ubuntu0.17 \
        libpython3.12-stdlib=3.12.3-1ubuntu0.17 \
        libpython3.12t64=3.12.3-1ubuntu0.17 \
        libsmartcols1=2.39.3-9ubuntu6.6 \
        libssl3t64=3.0.13-0ubuntu3.16 \
        libuuid1=2.39.3-9ubuntu6.6 \
        mount=2.39.3-9ubuntu6.6 \
        openssl=3.0.13-0ubuntu3.16 \
        perl-base=5.38.2-3.2ubuntu0.6 \
        python3.12-minimal=3.12.3-1ubuntu0.17 \
        python3.12=3.12.3-1ubuntu0.17 \
        util-linux=2.39.3-9ubuntu6.6 \
        zlib1g=1:1.3.dfsg-3.1ubuntu2.2 \
    && apt-get purge --yes libc6-dev libc-dev-bin linux-libc-dev python3-pip python3-wheel \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/*

RUN test "$(.venv/bin/python -c 'import platform; print(platform.python_version())')" = "3.12.3" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.__version__.split("+", 1)[0])')" = "2.13.0" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.version.cuda)')" = "13.0" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("ultralytics"))')" = "8.4.114" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("certifi"))')" = "2026.10.19" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("pillow"))')" = "13.0.0"

COPY src ./src
ENV PYTHONPATH=/opt/warehouse-vpc/src

RUN groupadd --gid 65532 warehouse-vpc \
    && useradd --uid 65532 --gid 65532 --no-create-home --shell /usr/sbin/nologin warehouse-vpc \
    && mkdir -p /opt/ml/input/data/training /opt/ml/checkpoints /opt/ml/model /opt/ml/output/data \
    && chown -R 65532:65532 /opt/ml \
    && chmod -R go-rwx /opt/ml \
    && .venv/bin/python -m compileall -q src

USER 0:0
RUN .venv/bin/python -m warehouse_vpc.cuda_entrypoint build-probe \
    && rm -rf /tmp/warehouse-vpc-runtime /tmp/Ultralytics
ENTRYPOINT ["/opt/warehouse-vpc/.venv/bin/python", "-m", "warehouse_vpc.cuda_entrypoint"]
CMD ["build-probe"]
