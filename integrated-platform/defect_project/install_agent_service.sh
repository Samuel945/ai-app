#!/usr/bin/env bash
# 安装 Agent Console 的 systemd 服务（在 WSL Ubuntu 内以 root 执行）
set -e
PROJECT=/home/zhangming/projects/kode-agent-sdk
mkdir -p "$PROJECT/logs"
cat > /etc/systemd/system/agent-console.service << 'EOF'
[Unit]
Description=Kode Agent Console Server (vision+agent integration)
After=network.target

[Service]
Type=simple
User=zhangming
WorkingDirectory=/home/zhangming/projects/kode-agent-sdk
ExecStart=/usr/bin/npx ts-node examples/console-server.ts
Restart=always
RestartSec=5
StandardOutput=append:/home/zhangming/projects/kode-agent-sdk/logs/agent-console.log
StandardError=append:/home/zhangming/projects/kode-agent-sdk/logs/agent-console.log

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable agent-console
systemctl restart agent-console
echo "agent-console service installed & started"
