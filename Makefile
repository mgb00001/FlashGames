PY ?= python3
VENV := .venv
BIN := $(VENV)/bin

.DEFAULT_GOAL := help

.PHONY: help
help:  ## Show this help
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk -F':.*?## ' '{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# --system-site-packages is required, not a convenience: GTK4/libadwaita bindings come
# from the distro (python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1) because pip-installing
# PyGObject needs a compiler and dev headers and frequently fails. Without this flag,
# `import gi` does not work inside the venv.
$(VENV)/pyvenv.cfg:
	$(PY) -m venv --system-site-packages $(VENV)
	$(BIN)/pip install -q --upgrade pip
	$(BIN)/pip install -q -e '.[dev]'

.PHONY: dev
dev: $(VENV)/pyvenv.cfg  ## Create the venv and install in editable mode
	@echo "Activate with: source $(BIN)/activate"

.PHONY: lint
lint: dev  ## ruff check + format check
	$(BIN)/ruff check src tests
	$(BIN)/ruff format --check src tests

.PHONY: fmt
fmt: dev  ## Apply ruff formatting and autofixes
	$(BIN)/ruff check --fix src tests
	$(BIN)/ruff format src tests

.PHONY: typecheck
typecheck: dev  ## mypy strict
	$(BIN)/mypy

.PHONY: test
test: dev  ## Run the test suite
	$(BIN)/pytest -q

.PHONY: check
check: lint typecheck test  ## Everything CI runs

.PHONY: doctor
doctor: dev  ## Run the health check against this machine
	$(BIN)/flashgames doctor

.PHONY: build-deb
build-deb:  ## Build the .deb (needs debhelper and dh-python)
	packaging/build-deb.sh

.PHONY: usb-kit
usb-kit: ## Assemble the USB kit (.deb + launcher; add OFFLINE=1 for the apt cache)
	packaging/usb-kit/build.sh $(if $(OFFLINE),--offline,)

.PHONY: gui
gui: dev  ## Run the app
	$(BIN)/flashgames-gui

.PHONY: clean
clean:  ## Remove build and cache artefacts
	rm -rf build dist src/*.egg-info .mypy_cache .ruff_cache .pytest_cache
	rm -f debian
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
