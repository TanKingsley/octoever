.PHONY: dev test lint clean install frontend frontend-dev frontend-crawl-lint frontend-crawl-test frontend-crawl-build

PYTHON := $(shell which python3.11 2>/dev/null || which python3)

install:
	$(PYTHON) -m pip install -e ".[dev]" -q
	@echo "✅ 依赖安装完成"

frontend:
	@echo "🏗️  构建智能提取前端 (frontend-extraction)..."
	cd frontend-extraction && npm install --silent && npm run build
	@echo "✅ 前端构建完成 → src/octoever/static/extraction-dist/"

frontend-dev:
	@echo "🔥 启动前端开发服务器 → http://localhost:5173"
	cd frontend-extraction && npm run dev

# 爬虫前端（frontend-crawl）质量闸：lint / 单测 / 构建（CI 同序，硬闸不吞错）
frontend-crawl-lint:
	cd frontend-crawl && npm run lint

frontend-crawl-test:
	cd frontend-crawl && npm run test

frontend-crawl-build:
	cd frontend-crawl && npm run build

dev:
	@echo "🚀 启动开发服务器 → http://localhost:8000"
	PYTHONPATH=src $(PYTHON) -m octoever.main

test:
	@echo "🧪 运行测试..."
	PYTHONPATH=src $(PYTHON) -m pytest tests/ -v

test-cov:
	@echo "📊 运行测试 + 覆盖率..."
	PYTHONPATH=src $(PYTHON) -m pytest tests/ --cov=src/octoever --cov-report=term-missing

lint:
	ruff check src/ tests/

clean:
	rm -rf data/chroma/ data/dev.db data/*.json data/default/
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@echo "🧹 清理完成"

static:
	@echo "🌐 仅前端 → http://localhost:8080"
	$(PYTHON) -m http.server 8080 -d src/octoever/static

docker:
	docker build -t octoever .
	docker compose up -d

db-init:
	@echo "📦 创建测试数据..."
	$(PYTHON) -c "\
from sqlalchemy import create_engine, text, inspect;\
from octoever.config import settings;\
e = create_engine(settings.database_url);\
insp = inspect(e);\
tables = insp.get_table_names();\
with e.connect() as c:\
    if 'users' not in tables:\
        c.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT)'));\
        c.execute(text(\"INSERT INTO users VALUES (1,'Alice','a@e.com'),(2,'Bob','b@e.com')\"));\
        print('users created');\
    else: print('users exists');\
    if 'orders' not in tables:\
        c.execute(text('CREATE TABLE orders (id INTEGER PRIMARY KEY, user_id INTEGER, total REAL, created_at TEXT)'));\
        c.execute(text(\"INSERT INTO orders VALUES (1,1,99.9,'2024-01-15'),(2,2,199,'2024-03-10')\"));\
        print('orders created');\
    else: print('orders exists');\
    c.commit();\
print('OK')\
"

shell:
	@echo "🐍 Python shell (octoever 已导入)..."
	PYTHONPATH=src $(PYTHON) -c "from octoever.config import settings; print('OctoEver ready.\\nSettings:', settings.database_url[:50]+'...')" && PYTHONPATH=src $(PYTHON)

logs:
	tail -f data/*.log 2>/dev/null || echo "无日志文件，服务日志在终端输出"

reset: clean db-init
	@echo "🔄 完全重置 + 初始化完成"

bench:
	@echo "⚡ 性能压测..."
	PYTHONPATH=src $(PYTHON) tests/benchmark.py

.PHONY: dev test lint clean install static docker test-cov db-init shell logs reset bench
