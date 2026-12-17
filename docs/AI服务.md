# 服务器 AI 服务

部署时通过密钥管理系统给所有后台进程注入同一份 BYQ_OPS_AI_KEY。首次部署可用以下命令在受控终端生成，单独备份，主密钥遗失后要重新录入供应商密钥。

```sh
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

登录后台，打开「模型管理」，填硅基流动模型标识、显示名称和密钥，保存草稿。混元选择本地工具。点测试后再发布，每次测试、发布、回滚都会发起一次小额流式请求。编辑和换密钥生成独立草稿。发布后再去供应商撤销旧密钥。停用立即阻止新请求。

已注册的学生端用设备令牌请求 GET /api/v1/ai/config，配置修订可用 ETag 校验。向 POST /api/v1/ai/chat/completions 发送当前 X-Config-Revision 和唯一 UUID 格式的 Idempotency-Key。请求冲突时查看 error，config_changed 需要重新取配置，duplicate_request 表示请求已经受理。

每个设备每天滚动限制 500 次，最多同时处理 3 个请求，超过 5 分钟的请求释放并发名额。每次最多生成 4096 个 token。后台仅保存调用编号、模型编号、用户编号、时间及完成状态，下一次请求清理一天前的调用记录。供应商限流时按 Retry-After 等待，流中断后保留已收到的部分。

流式响应按 [Flask 流式响应文档](https://flask.palletsprojects.com/en/stable/patterns/streaming/) 使用请求上下文读取并及时释放上游连接。
