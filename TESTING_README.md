# 测试指南

## 📋 为什么需要 clickhouse_local_test.py

`clickhouse_local_test.py` 是**本地测试版本**的一致性检查脚本，它与 `clickhouse_k8s.py` 的核心逻辑完全相同，但使用本地连接而不是 K8s port-forward。

### 主要用途

1. ✅ **快速验证**：在提交到生产环境前本地测试
2. ✅ **开发调试**：修改代码后快速验证
3. ✅ **学习演示**：不需要 K8s 环境就能演示功能
4. ✅ **回归测试**：确保代码修改没有破坏现有功能

---

## 🚀 快速开始本地测试

### 第一步：启动测试环境

```bash
# 启动两个 ClickHouse 实例
docker-compose -f docker-compose-clickhouse-test.yml up -d

# 等待启动（约15秒）
sleep 15
```

### 第二步：生成测试数据

根据需要选择测试场景：

```bash
# 选项1：基础测试（24个场景）
python3 comprehensive_test_data.py

# 选项2：生产边界测试（10个场景，包含10万行大表）
python3 test_production_edge_cases.py

# 选项3：副本同步延迟测试（4个场景）
python3 test_sync_delay_improved.py
```

### 第三步：运行一致性检查

```bash
python3 clickhouse_local_test.py
```

### 第四步：查看结果

```bash
# 查看日志
cat clickhouse_local_test_*.log

# 或直接查看控制台输出
```

### 第五步：清理环境

```bash
docker-compose -f docker-compose-clickhouse-test.yml down -v
```

---

## 📊 测试场景说明

### 1. 综合测试（comprehensive_test_data.py）

**包含24个场景**：
- 空表、小表、中表（1000行）
- Schema不匹配
- 表引擎不匹配
- 行缺失（单行、连续、分散）
- 数据不同（单列、多列、全部）
- 各种主键类型
- 常用数据类型
- 特殊字符处理
- NULL值处理

**适用于**：日常开发验证

**运行时间**：约5-10秒

### 2. 生产边界测试（test_production_edge_cases.py）

**包含10个关键场景**：
- NULL vs 空字符串（⭐️⭐️⭐️⭐️⭐️）
- 浮点精度
- Array/Map类型
- **10万行大表**（⭐️⭐️⭐️⭐️⭐️）
- 复合主键重复值
- 1MB超长字符串
- 多语言字符
- DateTime时区
- 特殊表名/列名

**适用于**：上线前最终验证

**运行时间**：约20-30秒（包含10万行大表）

### 3. 副本同步延迟测试（test_sync_delay_improved.py）

**包含4个场景**：
- 新增操作延迟
- 删除操作延迟
- 更新操作延迟
- 永久不一致（对照）

**适用于**：验证重新检查机制

**运行时间**：约10-15秒

---

## 🔧 测试环境说明

### Docker Compose 配置

```yaml
# docker-compose-clickhouse-test.yml
两个 ClickHouse 实例：
- 实例1：端口 8123
- 实例2：端口 8124
```

### Python 依赖

```bash
# 安装依赖
pip install -r clickhouse_requirements.txt

# 或使用虚拟环境
python3 -m venv test_venv
source test_venv/bin/activate
pip install -r clickhouse_requirements.txt
```

---

## 📝 修改和扩展测试

### 添加新测试场景

编辑 `comprehensive_test_data.py` 或 `test_production_edge_cases.py`：

```python
# 添加新场景
test_count += 1
print(f"\n[{test_count}] 测试X.X: 你的测试描述")

for client in [client1, client2]:
    client.command('''
        CREATE TABLE testdb.your_test_table (
            id UInt32,
            data String
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    
    # 插入测试数据
    data = [(1, 'test')]
    client.insert('testdb.your_test_table', data, column_names=['id', 'data'])
```

### 修改测试参数

在 `clickhouse_local_test.py` 中：

```python
# 修改批次大小
batch_size = 1000  # 默认值，可改为 5000

# 修改重新检查等待时间
wait_time = 5  # 默认5秒，可改为10秒
```

---

## 🎯 测试最佳实践

### 1. 首次使用

```bash
# 完整测试流程
docker-compose -f docker-compose-clickhouse-test.yml up -d
sleep 15
python3 test_production_edge_cases.py  # 运行最全面的测试
python3 clickhouse_local_test.py
docker-compose -f docker-compose-clickhouse-test.yml down -v
```

### 2. 日常开发

```bash
# 快速验证
docker-compose -f docker-compose-clickhouse-test.yml up -d
python3 comprehensive_test_data.py
python3 clickhouse_local_test.py
# 不关闭容器，方便下次测试
```

### 3. 上线前验证

```bash
# 完整的生产环境测试
docker-compose -f docker-compose-clickhouse-test.yml up -d
python3 test_production_edge_cases.py
python3 clickhouse_local_test.py
# 查看详细日志确认所有场景通过
cat clickhouse_local_test_*.log
docker-compose -f docker-compose-clickhouse-test.yml down -v
```

---

## 🔍 预期测试结果

### 综合测试预期结果

```
检查汇总:
检查的表总数: 24
确认的不匹配表: 11  # 这是预期的！
```

**说明**：11个不匹配是测试故意设置的，用于验证检测能力。

### 生产边界测试预期结果

```
检查汇总:
检查的表总数: 10
确认的不匹配表: 4   # 这是预期的！
```

**不匹配的表**（预期）：
- null_vs_empty: NULL vs 空字符串
- array_type: Array内容不同
- large_table: 10万行中1行缺失
- composite_pk_dup: 复合主键中1行缺失

**应该匹配的表**（预期）：
- float_precision: 浮点数
- long_string: 1MB字符串
- multilang: 多语言
- datetime_tz: 时区
- map_type: Map类型
- table-with-dash: 特殊表名

---

## ⚠️ 常见问题

### Q1: Docker 容器启动失败
```bash
# 检查端口占用
lsof -i :8123
lsof -i :8124

# 如果占用，先停止
docker-compose -f docker-compose-clickhouse-test.yml down
```

### Q2: 连接超时
```bash
# 增加等待时间
sleep 30  # 而不是15秒
```

### Q3: 测试数据已存在
```bash
# 清理并重新开始
docker-compose -f docker-compose-clickhouse-test.yml down -v
docker-compose -f docker-compose-clickhouse-test.yml up -d
```

### Q4: 想测试真实生产数据
```bash
# 不要在测试环境运行
# 而是配置 clickhouse_k8s.py 连接到生产环境
# 或者导出生产数据到本地测试
```

---

## 📚 相关文档

- `clickhouse_local_test.py` - 本地测试脚本
- `clickhouse_k8s.py` - 生产环境脚本
- `PRODUCTION_TEST_REPORT.md` - 详细测试报告
- `TESTING_GUIDE.md` - 完整测试指南
- `CODE_STRUCTURE.md` - 代码结构说明

---

## 🎉 总结

`clickhouse_local_test.py` 是**必不可少**的测试工具，它允许你：

✅ 在本地快速验证脚本功能  
✅ 无需 K8s 环境就能测试  
✅ 覆盖所有测试场景（38个）  
✅ 包含性能测试（10万行）  
✅ 5分钟内完成完整测试

**建议**：每次修改代码后都在本地测试，确保无误后再部署到生产环境。

