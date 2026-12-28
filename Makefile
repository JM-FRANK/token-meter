PYTHON ?= python3
CARGO ?= cargo
JOBS ?= 2
TARGET := collector/target
RUNTIME_FILES = token-meter meterd claude-sample $(wildcard token_meter/*.py) token_meter/report.template.html
CARGO_FLAGS := --manifest-path collector/Cargo.toml --target-dir $(TARGET) --release --locked -j $(JOBS)

.PHONY: release retention build size clean-build once watch report web demo test test-python test-rust test-browser dist

build:
	$(CARGO) build $(CARGO_FLAGS)
	install -m 755 $(TARGET)/release/meterd meterd
	install -m 755 $(TARGET)/release/claude-sample claude-sample

retention:
	$(PYTHON) -B token-meter retention

size:
	@du --bytes --total $(RUNTIME_FILES)

clean-build:
	$(CARGO) clean --manifest-path collector/Cargo.toml --target-dir $(TARGET)

once:
	./meterd once

watch:
	./meterd watch

report:
	$(PYTHON) -B token-meter report

web:
	$(PYTHON) -B token-meter web

demo:
	$(PYTHON) -B token-meter demo

test: build
	$(MAKE) test-rust
	$(MAKE) test-python

test-rust:
	$(CARGO) test $(CARGO_FLAGS) -- --test-threads=1

test-python:
	$(PYTHON) -B -m unittest discover -s tests -v

test-browser: demo
	node tests/test_dashboard.cjs

dist:
	$(PYTHON) -B scripts/package_source.py

release:
	./collector/build-release.sh
	$(PYTHON) -B scripts/package_release.py
	$(PYTHON) -B -m unittest discover -s tests -p test_release.py -v
