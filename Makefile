PYTHON ?= python3
CARGO ?= cargo
JOBS ?= 2
TARGET := collector/target
RUNTIME_FILES := token-meter meterd claude-sample claude_statusline.py retention.py meter.py web.py report.template.html \
                 agy.py i18n.py ledger.py migrate.py pricing.py sources.py subscriptions.py timestamps.py
CARGO_FLAGS := --manifest-path collector/Cargo.toml --target-dir $(TARGET) --release --locked -j $(JOBS)

.PHONY: release retention build size clean-build once watch report web demo test test-python test-rust test-browser dist

build:
	$(CARGO) build $(CARGO_FLAGS)
	install -m 755 $(TARGET)/release/meterd meterd
	install -m 755 $(TARGET)/release/claude-sample claude-sample

retention:
	$(PYTHON) -B retention.py

size:
	@du --bytes --total $(RUNTIME_FILES)

clean-build:
	$(CARGO) clean --manifest-path collector/Cargo.toml --target-dir $(TARGET)

once:
	./meterd once

watch:
	./meterd watch

report:
	$(PYTHON) -B meter.py

web:
	$(PYTHON) -B web.py

demo:
	$(PYTHON) -B demo.py

test: build
	$(MAKE) test-rust
	$(MAKE) test-python

test-rust:
	$(CARGO) test $(CARGO_FLAGS) -- --test-threads=1

test-python:
	$(PYTHON) -B -m unittest discover -v

test-browser: demo
	node test_dashboard.cjs

dist:
	$(PYTHON) -B package_source.py

release:
	./collector/build-release.sh
	$(PYTHON) -B package_release.py
	$(PYTHON) -B test_release.py
