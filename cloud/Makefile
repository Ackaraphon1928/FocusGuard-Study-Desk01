.PHONY: package deploy-archive

ARCHIVE = python3 scripts/build_deploy_archive.py --site build/site --placeholder infra/placeholder.zip --src src/parentsense_cloud

package:
	rm -rf build
	mkdir -p build dist
	uv export --no-dev --frozen --no-emit-project --no-emit-package parentsense-contracts -o build/requirements.txt
	python3.12 -m pip install --platform manylinux2014_aarch64 --implementation cp --python-version 3.12 --only-binary=:all: --target build/site -r build/requirements.txt
	cp -r src/parentsense_cloud ../contracts/src/parentsense_contracts build/site/
	$(ARCHIVE) --out dist/lambda.zip

# The archive Terraform deploys: byte-identical for identical inputs.
deploy-archive: package
	$(ARCHIVE) --out infra/out/lambda.zip
