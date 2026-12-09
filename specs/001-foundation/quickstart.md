# Local checks (synthetic only)

Create an isolated Python 3.11+ environment and install the locked development dependencies:

```powershell
uv sync --extra dev --frozen
uv run --frozen --extra dev ruff check .
uv run --frozen --extra dev pytest -q -m 'not integration'
uv run --frozen --extra dev pre-commit install
```

For PostgreSQL checks use a disposable database only. The following password is deliberately
synthetic, not a service credential. The port is loopback-only. Data uses a disposable anonymous
Docker volume outside source so it survives a container restart until explicit cleanup:

```powershell
docker run --detach --name pao-foundation-test --publish 127.0.0.1::5432 --env POSTGRES_USER=pao_test --env POSTGRES_PASSWORD=synthetic-local-only --env POSTGRES_DB=pao_test postgres:17
docker exec pao-foundation-test pg_isready -U pao_test -d pao_test
docker port pao-foundation-test 5432
# Replace PORT with the reported loopback host port; wait for pg_isready success.
# Docker can reassign this ephemeral port on restart: run docker port again afterward.
$env:PAO_TEST_DATABASE_URL='postgresql://pao_test:synthetic-local-only@127.0.0.1:PORT/pao_test'
uv run --frozen --extra dev pytest -q
uv run --frozen --extra dev python -m pao.demo
uv run --frozen --extra dev python -m pao.demo
uv run --frozen --extra dev pre-commit run --all-files
# After inspecting the disposable container identity:
docker stop pao-foundation-test
docker rm --volumes pao-foundation-test
```

Second demo invocation reports no repeated work. Without the database variable integration tests
skip explicitly. Tests use unique synthetic keys and leave cleanup to disposable-container removal.
Do not point these commands at production. This is not an Outlook/LLM demo.
