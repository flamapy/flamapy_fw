.ONESHELL:

.PHONY: build
build:
	rm -rf dist
	python -m build

upload-testpypi:
	python3 -m twine upload --repository testpypi dist/*

upload-pypi:
	python3 -m twine upload --repository pypi dist/*

lint:
	echo "To lint this project, make sure that you have installed the core" >&2;
	ruff check .

mypy:
	echo "To lint this project, make sure that you have installed the core" >&2;
	mypy -p flamapy

test:
	python -m pytest -sv

cov:
	coverage run --source=flamapy -m pytest
	coverage report
	coverage html

start:
	hug -f flamapy/endpoint/diverso-lab.py

start-cli:
	hug -f flamapy/endpoint/diverso-lab.py -c

dev:
	python3 -m venv env
	./env/bin/python -m pip install -e ".[dev]"

git-pull:
	echo ${PLUGIN_PATHS} | awk -F: '{ for (i=1; i<=NF; i++) {cd $i;git pull}}'
clean:
	rm -rf ./env
	rm -rf ./flamapy/metamodels/
