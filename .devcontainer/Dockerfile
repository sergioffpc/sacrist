# Development environment of sacrist: Python for the tool itself, and the
# Clang 22, lld, CMake, Ninja and ccache that sacrist drives.

# Both images are pinned by digest, so that a tag that moves changes nothing.
# Dependabot updates the tag and the digest together.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM docker.io/library/ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd

# clang-22 brings libstdc++, the default standard library. libc++ is that of a
# package with the strict preset, and libclang-rt-dev holds the sanitizer
# runtimes.
RUN apt-get update \
  && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    bash-completion \
    ca-certificates \
    ccache \
    clang-22 \
    clang-format-22 \
    clang-tidy-22 \
    clangd-22 \
    cmake \
    curl \
    gh \
    git \
    less \
    libc++-22-dev \
    libc++abi-22-dev \
    libclang-rt-22-dev \
    lld-22 \
    lldb-22 \
    llvm-22 \
    locales \
    ninja-build \
    openssh-client \
    pipx \
    python3 \
    python3-venv \
  && rm -rf /var/lib/apt/lists/*

# The packages only put names such as clang++-22 in PATH, and sacrist looks for
# clang++.
RUN ln -s /usr/lib/llvm-22/bin/* /usr/local/bin/

# VS Code passes the LANG of the host to its terminals: without the locale,
# bash warns on every start.
RUN locale-gen en_US.UTF-8
ENV LANG=en_US.UTF-8

COPY --from=uv /uv /uvx /usr/local/bin/

# The base image's user has UID 1000: rename it to dev. The gh and
# claude directories are created here so that the volumes mounted on them are
# owned by dev.
RUN usermod --login dev --home /home/dev --move-home ubuntu \
  && groupmod --new-name dev ubuntu \
  && install -d -o dev -g dev -m 0700 /home/dev/.config /home/dev/.config/gh \
    /home/dev/.claude

USER dev
ENV PATH="/home/dev/.local/bin:${PATH}"

# CLAUDE_CONFIG_DIR brings .claude.json into the directory that the volume
# keeps; by default it is in the home directory.
ENV CLAUDE_CONFIG_DIR=/home/dev/.claude
RUN curl -fsSL https://claude.ai/install.sh -o /tmp/claude-install.sh \
  && bash /tmp/claude-install.sh \
  && rm /tmp/claude-install.sh
