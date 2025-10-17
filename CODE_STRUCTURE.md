# ClickHouse 一致性检查脚本 - 代码结构说明

## 📋 代码分层架构

### 第一层：主程序（main）
**职责**: 整体流程控制
- 连接 ClickHouse
- 遍历数据库和表
- 调用第二层函数进行检查
- 生成汇总报告

### 第二层：表级别操作
**职责**: 针对单个表的完整检查流程

#### 1. `recheck_table_mismatches()`
重新检查一个表的所有不匹配行
- 输入: 表信息、不匹配行列表
- 处理: 等待同步、遍历所有不匹配行
- 输出: 更新后的表信息或 None（已同步）

### 第三层：行级别操作
**职责**: 针对单行数据的检查逻辑

#### 2. `recheck_single_row()`
分发器：根据不匹配类型调用对应处理函数
- `missing_in_instance1` → `recheck_missing_row()`
- `missing_in_instance2` → `recheck_missing_row()`
- `completely_different` → `recheck_different_row()`
- `partially_different` → `recheck_different_row()`

#### 3. `recheck_missing_row()`
处理缺失行的重新检查
- 尝试通过主键查找
- 判断是否已同步、仍缺失、或数据不同

#### 4. `recheck_different_row()`
处理数据不同行的重新检查
- 重新获取两边数据
- 判断: 双删除 / 一方删除 / 已同步 / 仍不匹配

### 第四层：基础工具函数
**职责**: 底层数据操作

#### 5. `find_row_by_primary_key()`
通过主键查找行
- 构建 WHERE 子句
- 处理 NULL、字符串转义
- 执行查询返回结果

#### 其他工具函数
- `get_table_schema()` - 获取表结构
- `compare_schemas()` - 对比 Schema
- `get_primary_key()` - 获取主键
- `get_columns()` - 获取列名

---

## 🎯 重构前后对比

### 重构前（140行）
```python
# 主程序中直接写了140行嵌套逻辑
for table_info in mismatched_tables:
    database = table_info['database']
    ...
    for row_info in mismatched_rows:
        if mismatch_type == 'missing_in_instance1':
            # 30行代码
        elif mismatch_type == 'missing_in_instance2':
            # 30行代码
        elif mismatch_type in ['completely_different', ...]:
            # 40行代码
        ...
```
**问题**:
- ❌ 嵌套层次深（4-5层）
- ❌ 单个函数过长
- ❌ 逻辑混乱，难以理解
- ❌ 难以测试和维护
- ❌ 代码重复

### 重构后（4行）
```python
# 主程序简洁清晰
for table_info in mismatched_tables:
    result = recheck_table_mismatches(client1, client2, table_info, log_file)
    if result is not None:
        confirmed_mismatches.append(result)
```
**优势**:
- ✅ 职责清晰，单一功能
- ✅ 易于理解和维护
- ✅ 易于单元测试
- ✅ 代码复用性强
- ✅ 修改影响范围小

---

## 📊 函数调用关系图

```
main()
  └─> recheck_table_mismatches() [表级别]
        ├─> 等待同步
        ├─> 遍历行
        └─> recheck_single_row() [行级别]
              ├─> recheck_missing_row() [缺失行处理]
              │     └─> find_row_by_primary_key() [基础工具]
              │
              └─> recheck_different_row() [不同行处理]
                    └─> find_row_by_primary_key() × 2 [基础工具]
```

---

## 🔍 各函数详细说明

### 1. recheck_table_mismatches()
**参数**:
- `client1, client2`: ClickHouse 客户端
- `table_info`: 表信息字典
- `log_file`: 日志文件对象
- `wait_time`: 等待时间（默认5秒）

**返回**:
- `table_info`: 如果仍有不匹配
- `None`: 如果全部已同步

**逻辑流程**:
1. 检查是否需要跳过（Schema/引擎问题）
2. 等待副本同步
3. 遍历每个不匹配行，调用 `recheck_single_row()`
4. 统计结果并返回

---

### 2. recheck_single_row()
**参数**:
- `client1, client2`: ClickHouse 客户端
- `database, table`: 数据库和表名
- `row_info`: 行信息字典
- `primary_key_cols, all_columns`: 列信息
- `log_file`: 日志文件对象

**返回**:
- `(True, None)`: 已解决
- `(False, row_info)`: 仍不匹配

**逻辑**:
根据 `row_info['type']` 分发到具体处理函数

---

### 3. recheck_missing_row()
**参数**:
- `client`: 要检查的 ClickHouse 客户端
- `database, table`: 数据库和表名
- `row_info`: 行信息
- `primary_key_cols, all_columns`: 列信息
- `instance_name`: 实例名称（用于日志）
- `log_file`: 日志文件对象

**返回**:
- `(True, None)`: 已同步
- `(False, row_info)`: 仍缺失或数据不同

**处理流程**:
1. 通过主键查找行
2. 如果未找到 → 仍缺失
3. 如果找到 → 对比数据是否匹配

---

### 4. recheck_different_row()
**参数**:
- `client1, client2`: ClickHouse 客户端
- `database, table`: 数据库和表名
- `row_info`: 行信息
- `primary_key_cols, all_columns`: 列信息
- `log_file`: 日志文件对象

**返回**:
- `(True, None)`: 已解决（同步或双删除）
- `(False, row_info)`: 仍不匹配

**处理流程**:
1. 重新获取两边的行数据
2. 判断4种情况:
   - 双方都删除 → 已解决
   - 一方删除 → 仍不匹配
   - 数据一致 → 已同步
   - 数据不一致 → 仍不匹配

---

### 5. find_row_by_primary_key()
**参数**:
- `client`: ClickHouse 客户端
- `database, table`: 数据库和表名
- `primary_key_cols`: 主键列名列表
- `pk_values`: 主键值列表
- `all_columns`: 所有列名列表

**返回**:
- `tuple`: 行数据
- `None`: 未找到

**实现细节**:
- 构建 WHERE 子句（处理 NULL、字符串转义）
- 执行 SELECT 查询
- 返回第一行或 None

---

## 💡 设计优势

### 1. 单一职责原则
每个函数只做一件事：
- 表级处理 vs 行级处理
- 缺失行 vs 不同行
- 数据查询 vs 业务逻辑

### 2. 开放封闭原则
- 新增不匹配类型？只需添加新的处理函数
- 修改重新检查逻辑？只影响对应函数

### 3. 依赖倒置
- 高层（main）依赖抽象（recheck_table_mismatches）
- 底层（find_row）不依赖高层

### 4. 易于测试
每个函数都可以独立测试：
```python
# 测试缺失行重新检查
result = recheck_missing_row(mock_client, 'db', 'table', ...)
assert result == (True, None)

# 测试不同行重新检查
result = recheck_different_row(mock_client1, mock_client2, ...)
assert result == (False, row_info)
```

### 5. 代码复用
- `find_row_by_primary_key()` 被多处复用
- `recheck_missing_row()` 处理两种缺失情况

---

## 📈 可扩展性

### 新增不匹配类型
只需3步：
1. 在 `recheck_single_row()` 添加新分支
2. 实现新的处理函数
3. 更新统计逻辑

### 修改重新检查策略
只需修改 `recheck_table_mismatches()`：
- 修改等待时间
- 添加重试机制
- 批量处理行

### 优化查询性能
只需优化 `find_row_by_primary_key()`：
- 添加缓存
- 批量查询
- 并行查询

---

## 🎓 学习建议

### 阅读顺序
1. 先看 `main()` 了解整体流程
2. 再看 `recheck_table_mismatches()` 了解表级处理
3. 然后看 `recheck_single_row()` 了解分发逻辑
4. 最后看具体的处理函数了解细节

### 修改建议
- 修改业务逻辑 → 找对应层级的函数
- 添加新功能 → 参考现有函数结构
- 优化性能 → 优化底层工具函数

---

## 📝 总结

通过分层重构：
- **主程序**: 从 800+ 行降到 4 行（重新检查部分）
- **可读性**: 从嵌套5层到嵌套2层
- **可维护性**: 每个函数职责清晰，易于理解和修改
- **可测试性**: 每个函数可独立测试
- **可扩展性**: 新增功能影响范围小

**代码即文档**：通过良好的结构和命名，代码本身就是最好的文档！

