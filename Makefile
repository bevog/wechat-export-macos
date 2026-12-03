.PHONY: build keys decrypt list help

help:
	@echo "Targets:"
	@echo "  make build    - 编译密钥扫描器"
	@echo "  make keys     - 提取密钥 (需 sudo + 微信已登录)"
	@echo "  make decrypt  - 解密数据库"
	@echo "  make list     - 列出会话"
	@echo "  make deps     - 安装 Python 依赖"

deps:
	pip3 install -r requirements.txt

build:
	cc -O2 -o find_all_keys_macos find_all_keys_macos.c -framework Foundation

keys: build
	sudo ./find_all_keys_macos

decrypt:
	python3 decrypt_db.py

list:
	python3 export_chat.py --list
