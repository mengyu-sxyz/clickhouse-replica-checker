# ClickHouse 一致性检查脚本 - 测试指南

## 📋 概述

本指南介绍如何测试和验证 ClickHouse Kubernetes 副本一致性检查脚本的正确性和可靠性。

---

## 📂 相关文件

### 核心脚本
- `clickhouse_k8s.py` - 生产环境脚本（K8s 环境）
- `clickhouse_local_test.py` - 本地测试脚本（Docker 环境）

### 测试相关
- `test_suite.md` - 完整测试用例清单（P0-P3，共70+测试场景）
- `comprehensive_test_data.py` - 全面测试数据生成脚本
- `run_comprehensive_test.sh` - 自动化测试执行脚本
- `final_test_report.md` - 最终测试报告
- `TESTING_GUIDE.md` - 本文档

### Docker 环境
- `docker-compose-clickhouse-test.yml` - 测试环境配置
- `check_env.sh` - 环境检查脚本

### 文档
- `CODE_STRUCTURE.md` - 代码结构说明
- `clickhouse_k8s_README.md` - 主脚本使用说明
- `QUICKSTART.md` - 快速开始指南

---

## 🚀 快速测试

### 前置条件
```bash
# 1. 确保 Docker 已安装并运行
docker --version

# 2. 激活 Python 虚拟环境
source clickhouse_venv/bin/activate

# 3. 确认依赖已安装
pip list | grep clickhouse-connect
```

### 运行完整测试
```bash
# 自动化测试（推荐）
AUTO_CLEANUP=1 bash run_comprehensive_test.sh

# 或手动步骤
bash check_env.sh                              # 检查环境
docker-compose -f docker-compose-clickhouse-test.yml up -d  # 启动
python3 comprehensive_test_data.py              # 生成数据
python3 clickhouse_local_test.py                # 运行测试
docker-compose -f docker-compose-clickhouse-test.yml down -v  # 清理
```

---

## 📊 测试用例覆盖

### P0 核心功能测试（必须100%通过）
✅ **数据一致性**
- 空表（0行）
- 小表（5行）
- 中表（1000行）

✅ **Schema 比较**
- 列类型不匹配
- 列数不同
- 列名不同

✅ **引擎检查**
- 引擎不匹配
- 对称性检查

✅ **行缺失检测**
- 实例1缺失行
- 实例2缺失行
- 连续缺失
- 分散缺失

✅ **数据差异**
- 单列不同
- 多列不同
- 所有列不同

✅ **主键支持**
- 单列整数主键
- 单列字符串主键
- 复合主键（2列）
- 复合主键（3列）
- 无主键

### P1 重要功能测试（需≥95%通过）
✅ **数据类型**
- 整数类型（Int8/16/32/64, UInt*）
- 浮点类型（Float32/64）
- 字符串类型
- 日期时间类型
- Nullable 类型

✅ **特殊字符**
- 单引号、双引号
- 反斜杠
- 换行符、制表符
- 中文、Emoji

✅ **NULL 值处理**
- NULL 值存在
- NULL vs 非NULL 不匹配

✅ **引擎跳过**
- View 表
- MaterializedView 表
- Distributed 表

---

## 🔍 验证结果

### 查看测试报告
测试完成后会生成以下文件：
- `clickhouse_local_test_YYYYMMDD_HHMMSS.log` - 详细日志
- `test_report_YYYYMMDD_HHMMSS.md` - 自动生成的测试报告
- `final_test_report.md` - 最终总结报告

### 成功标准
```
P0 测试通过率: 100%  ✅
P1 测试通过率: ≥95%  ✅
总体通过率: ≥98%    ✅
```

### 预期输出示例
```
======================================================================
检查汇总:
======================================================================
检查的表总数: 25
跳过的表 (非副本表): 1
数据匹配的表: 13
确认的不匹配表: 11  # 这是预期的！（测试故意设置的不匹配）
```

---

## 🐛 故障排查

### 问题1: Docker 未运行
```bash
❌ 错误: Docker 未运行
✅ 解决: 启动 Docker Desktop
```

### 问题2: 端口占用
```bash
❌ 错误: port 8123 already in use
✅ 解决: 
docker ps | grep clickhouse
docker stop <container_id>
```

### 问题3: ClickHouse 启动超时
```bash
❌ 错误: ClickHouse 启动超时
✅ 解决: 
# 增加等待时间
docker-compose up -d
sleep 30  # 等待更长时间
```

### 问题4: 测试数据生成失败
```bash
❌ 错误: Authentication failed
✅ 解决: 
# 检查 docker-compose-clickhouse-test.yml
# 确认包含: CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT: 1
```

---

## 🔧 自定义测试

### 添加新测试场景

1. **编辑 `comprehensive_test_data.py`**
```python
# 在适当位置添加
test_count += 1
print(f"\n[{test_count}] 测试X.X: 你的测试描述")
for client in [client1, client2]:
    client.command('''
        CREATE TABLE testdb.your_test_table (
            id UInt32,
            ...
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    # 插入测试数据
    data = [...]
    client.insert('testdb.your_test_table', data, ...)
```

2. **运行测试验证**
```bash
python3 comprehensive_test_data.py
python3 clickhouse_local_test.py
```

### 修改测试参数
```python
# 在 clickhouse_local_test.py 中
batch_size = 1000  # 批次大小
wait_time = 5      # 重新检查等待时间
```

---

## 📈 性能测试

### 大数据量测试
修改 `comprehensive_test_data.py`：
```python
# 测试10万行
for i in range(0, 100000, 1000):
    data = [(j, f'data_{j}') for j in range(i, min(i + 1000, 100000))]
    client.insert('testdb.large_table', data, ...)
```

### 性能基准
- **小表 (<100行)**: < 1秒
- **中表 (1000行)**: 1-2秒
- **大表 (10000行)**: 5-10秒
- **超大表 (100000行)**: 30-60秒

---

## ✅ 测试检查清单

在发布到生产环境前，确保：

- [ ] 所有 P0 测试 100% 通过
- [ ] 所有 P1 测试 ≥95% 通过
- [ ] 查看详细日志无异常错误
- [ ] 性能测试满足预期
- [ ] 特殊字符处理正确
- [ ] NULL 值处理正确
- [ ] 复合主键正常工作
- [ ] 重新检查机制有效
- [ ] 资源清理正常（端口转发、连接）

---

## 📚 延伸阅读

- [ClickHouse 官方文档](https://clickhouse.com/docs)
- [clickhouse-connect 文档](https://github.com/ClickHouse/clickhouse-connect)
- [Kubernetes port-forward](https://kubernetes.io/docs/tasks/access-application-cluster/port-forward-access-application-cluster/)

---

## 🆘 获取帮助

如果遇到问题：
1. 查看 `clickhouse_local_test_YYYYMMDD_HHMMSS.log` 详细日志
2. 检查 Docker 容器状态: `docker ps`
3. 查看 ClickHouse 日志: `docker logs clickhouse_test_instance1`
4. 参考 `CODE_STRUCTURE.md` 了解代码结构

---

**最后更新**: 2025-10-18  
**测试版本**: v1.0（基于主键比较算法）  
**测试状态**: ✅ 全部通过

