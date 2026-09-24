# syntax=docker/dockerfile:1.7

FROM ghcr.io/astral-sh/uv@sha256:f6edac8c6d516a01a5387a8655c97481e0db46dd0a62ab62f41e5b2294376f6e AS uv
FROM pytorch/pytorch@sha256:db80a41f8428644cebcb3d75b0b62df334ab6c0e75785951eb25f48bfbd42407

ARG WAREHOUSE_VPC_REPOSITORY_COMMIT
RUN test "${#WAREHOUSE_VPC_REPOSITORY_COMMIT}" = 40 \
    && ! printf '%s' "$WAREHOUSE_VPC_REPOSITORY_COMMIT" | grep -q '[^0-9a-f]'
LABEL org.opencontainers.image.revision=$WAREHOUSE_VPC_REPOSITORY_COMMIT

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLCONFIGDIR=/tmp/warehouse-vpc-matplotlib \
    UV_CACHE_DIR=/tmp/uv-cache \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    YOLO_CONFIG_DIR=/tmp/warehouse-vpc-yolo \
    YOLO_OFFLINE=true

COPY --from=uv /uv /uvx /usr/local/bin/

WORKDIR /opt/warehouse-vpc
COPY pyproject.toml uv.lock ./
RUN uv venv --system-site-packages --python /usr/bin/python .venv \
    && uv export --quiet --frozen --no-dev --no-emit-project --format requirements-txt \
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
    && uv pip uninstall --python /usr/bin/python --break-system-packages pillow \
    && rm -f /tmp/requirements.txt /usr/local/bin/uv /usr/local/bin/uvx \
    && rm -rf /tmp/uv-cache \
    && test "$(.venv/bin/python -c 'import platform; print(platform.python_version())')" = "3.12.3" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.__version__.split("+", 1)[0])')" = "2.13.0" \
    && test "$(.venv/bin/python -c 'import torch; print(torch.version.cuda)')" = "13.0" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("ultralytics"))')" = "8.4.114" \
    && test "$(.venv/bin/python -c 'import importlib.metadata; print(importlib.metadata.version("pillow"))')" = "12.3.0"

RUN apt-get purge --yes libc6-dev linux-libc-dev \
    && rm -rf /var/lib/apt/lists/* /var/cache/apt/*

COPY src ./src
ENV PYTHONPATH=/opt/warehouse-vpc/src

RUN groupadd --gid 65532 warehouse-vpc \
    && useradd --uid 65532 --gid 65532 --no-create-home --shell /usr/sbin/nologin warehouse-vpc \
    && mkdir -p /opt/ml/input/data/training /opt/ml/checkpoints /opt/ml/model /opt/ml/output/data /tmp/warehouse-vpc-matplotlib /tmp/warehouse-vpc-yolo \
    && chown -R 65532:65532 /opt/ml /tmp/warehouse-vpc-matplotlib /tmp/warehouse-vpc-yolo \
    && chmod -R go-rwx /opt/ml /tmp/warehouse-vpc-matplotlib /tmp/warehouse-vpc-yolo \
    && .venv/bin/python -m compileall -q src

USER 65532:65532
ENTRYPOINT ["/opt/warehouse-vpc/.venv/bin/python", "-m", "warehouse_vpc.modeling.cuda_training"]
CMD ["build-probe"]
