# ClickHouse Kubernetes 副本一致性检查工具

## 📋 功能说明

这个脚本用于检查 Kubernetes 中两个 ClickHouse 实例之间的数据一致性，特别适用于：
- 副本一致性验证
- 数据迁移验证
- 主从同步检查

## 🚀 使用方法

### 1. 安装依赖

```bash
pip install -r clickhouse_requirements.txt
```

或者直接安装：
```bash
pip install clickhouse-connect
```

### 2. 配置脚本

编辑 `clickhouse_k8s.py` 文件的配置部分（第12-32行）：

```python
# K8s 配置
K8S_NAMESPACE = "clickhouse"  # 你的命名空间
K8S_CONTEXT = "sentio-sea"    # 你的 K8s 上下文
CONTAINER_NAME = "clickhouse" # 容器名称

# ClickHouse 实例配置
INSTANCE_1 = {
    'name': 'test-clickhouse-test-part-a-0-0-0',  # Pod 名称
    'port': 9000,      # ClickHouse 端口（通常是 9000）
    'local_port': 9100, # 本地转发端口（避免冲突）
}

INSTANCE_2 = {
    'name': 'test-clickhouse-test-part-a-0-1-0',  # Pod 名称
    'port': 9000,
    'local_port': 9101,
}

# ClickHouse 认证（如果需要）
CLICKHOUSE_USER = "default"
CLICKHOUSE_PASSWORD = ""  # 留空如果没有密码
```

### 3. 运行脚本

```bash
python3 clickhouse_k8s.py
```

## 🔍 脚本工作原理

1. **自动端口转发**: 使用 `kubectl port-forward` 将 K8s 中的 ClickHouse 端口转发到本地
2. **三层检查机制**:
   - 第一层：比较行数（最快）
   - 第二层：比较数据校验和（快速）
   - 第三层：逐行详细比较（准确）
3. **智能重试**: 对不匹配的表自动重试 3 次（等待副本同步）
4. **自动清理**: 脚本结束时自动关闭端口转发

## 📊 输出说明

### 控制台输出
- ✅ 表示数据一致
- ❌ 表示数据不一致
- ⚠️ 表示需要注意的警告
- ⏭️ 表示跳过的表（如视图、分布式表等）

### 日志文件
脚本会生成详细的日志文件：`clickhouse_k8s_comparison_YYYYmmdd_HHMMSS.log`

日志包含：
- 详细的比较过程
- 不匹配的具体数据
- 统计汇总

## ⚙️ 高级配置

### 检查特定数据库

修改脚本第 54 行的 `system_databases`，添加要排除的数据库：

```python
system_databases = {'system', 'INFORMATION_SCHEMA', 'information_schema', 'test'}
```

### 调整重试次数和等待时间

修改脚本第 465 行：

```python
max_retries = 5  # 改为 5 次重试
wait_time = 10   # 改为等待 10 秒
```

### 调整批量大小

修改脚本第 427 行：

```python
batch_size = 5000  # 增大批量大小以提高性能
```

## 🛠️ 故障排除

### 问题 1：端口转发失败
**错误**: `❌ 端口转发启动失败`

**解决方案**:
1. 检查 Pod 名称是否正确：
   ```bash
   kubectl get pods -n clickhouse --context sentio-sea
   ```
2. 确认本地端口未被占用：
   ```bash
   lsof -i :9100
   lsof -i :9101
   ```
3. 检查 kubectl 权限

### 问题 2：连接 ClickHouse 失败
**错误**: `❌ 实例连接失败`

**解决方案**:
1. 确认 ClickHouse 端口是 9000（native protocol）而不是 8123（HTTP）
2. 检查是否需要用户名和密码
3. 手动测试端口转发：
   ```bash
   kubectl port-forward pod/test-clickhouse-test-part-a-0-0-0 9100:9000 -n clickhouse --context sentio-sea
   # 在另一个终端测试连接
   clickhouse-client --host localhost --port 9100
   ```

### 问题 3：权限不足
**错误**: `Error from server (Forbidden)`

**解决方案**:
确保你的 K8s 账号有足够的权限：
```bash
kubectl auth can-i get pods -n clickhouse --context sentio-sea
kubectl auth can-i port-forward pods -n clickhouse --context sentio-sea
```

## 📝 注意事项

1. **端口选择**: 确保本地端口（9100、9101）没有被其他程序占用
2. **ClickHouse 端口**: 
   - Native protocol: 9000（本脚本使用）
   - HTTP protocol: 8123
3. **网络稳定性**: 确保到 K8s 集群的网络连接稳定
4. **资源消耗**: 大表的详细比较可能消耗较多时间和资源
5. **只读操作**: 本脚本只执行读取操作，不会修改任何数据

## 🔧 手动测试连接

如果脚本有问题，可以手动测试：

```bash
# 1. 启动端口转发
kubectl port-forward pod/test-clickhouse-test-part-a-0-0-0 9100:9000 -n clickhouse --context sentio-sea &

# 2. 测试连接（使用 clickhouse-client）
clickhouse-client --host localhost --port 9100 --query "SELECT version()"

# 3. 或使用 Python 测试
python3 -c "
import clickhouse_connect
client = clickhouse_connect.get_client(host='localhost', port=9100)
print(client.query('SELECT version()').result_rows[0][0])
"
```

## 📚 相关文档

- [ClickHouse 官方文档](https://clickhouse.com/docs)
- [clickhouse-connect Python 库](https://clickhouse.com/docs/en/integrations/python)
- [Kubernetes Port Forward](https://kubernetes.io/docs/tasks/access-application-cluster/port-forward-access-application-cluster/)

## 🤝 支持

如果遇到问题，请检查：
1. 日志文件中的详细错误信息
2. K8s Pod 的状态和日志
3. ClickHouse 的配置和日志

