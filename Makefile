UVX ?= uvx

.PHONY: build test lint fmt clean

build:
	scripts/build.sh dist/hf-shared

test:
	$(UVX) --with pytest pytest

lint:
	$(UVX) ruff check .
	$(UVX) ruff format --check .
	$(UVX) --from shellcheck-py shellcheck -x install.sh uninstall.sh scripts/*.sh sbin/shared-data-fixperms

fmt:
	$(UVX) ruff check --fix .
	$(UVX) ruff format .

clean:
	rm -rf dist
