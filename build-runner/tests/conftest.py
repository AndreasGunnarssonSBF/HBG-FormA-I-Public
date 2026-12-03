import os

os.environ.setdefault("BUILD_RUNNER_TOKEN", "test-token")
os.environ.setdefault("BUILDWORK_VOLUME", "formai_buildwork")
os.environ.setdefault("BUILDBOX_IMAGE", "forma-buildbox:local")
os.environ.setdefault("BUILD_NET", "formai_build-net")
