.PHONY: package
package:
	rm -rf build
	mkdir -p build dist
	uv export --no-dev --frozen --no-emit-project --no-emit-package parentsense-contracts -o build/requirements.txt
	python3.12 -m pip install --platform manylinux2014_aarch64 --implementation cp --python-version 3.12 --only-binary=:all: --target build/site -r build/requirements.txt
	cp -r src/parentsense_cloud ../contracts/src/parentsense_contracts build/site/
	rm -f dist/lambda.zip
	cd build/site && zip -qr ../../dist/lambda.zip . -x '*/__pycache__/*' '*.pyc'
