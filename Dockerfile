FROM python:3.12-slim

WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir .

ENV SIGNPILOT_HOME=/data
VOLUME ["/data"]

# 默认用于定时 / 云端 / 自托管命令行执行：
#   docker run --rm -e SECRETS_JSON="$SECRETS_JSON" -v "$PWD/my_recipes:/recipes:ro" signpilot --recipe-dir /recipes run --yes --json
# 也可以覆盖为 mcp / doctor / import-ledger 等子命令。
ENTRYPOINT ["signpilot"]
CMD ["doctor"]
