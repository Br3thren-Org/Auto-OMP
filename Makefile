# All tests, or those named: make test T="tests.test_life tests.test_pilot"
.PHONY: test
test:
	@python3 -B tests/run.py $(T)
