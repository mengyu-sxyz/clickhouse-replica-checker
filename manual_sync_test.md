# 副本同步延迟测试 - 手动测试指南

## 🎯 测试目标
验证脚本能否正确区分"临时副本延迟"和"真实数据丢失"

## 📋 测试步骤

### 步骤1: 启动环境
```bash
docker-compose -f docker-compose-clickhouse-test.yml up -d
sleep 15  # 等待启动
source clickhouse_venv/bin/activate
```

### 步骤2: 设置测试数据（包含延迟）
```bash
python3 test_sync_delay_improved.py &
```

**重要**: 看到"请立即运行"提示后，**立即**执行下一步（不要等待）

### 步骤3: 立即运行检查（在数据同步前）
在另一个终端中立即运行：
```bash
cd /Users/limengyu/Desktop
source clickhouse_venv/bin/activate

# 创建临时检查脚本
python3 << 'SCRIPT'
import clickhouse_connect
import time
from clickhouse_local_test import (
    get_table_engine, get_primary_key, get_columns,
    compare_schemas, recheck_table_mismatches
)

client1 = clickhouse_connect.get_client(host='localhost', port=8123, username='default', password='')
client2 = clickhouse_connect.get_client(host='localhost', port=8124, username='default', password='')

print("="*70)
print("副本同步延迟测试 - 检查阶段")
print("="*70)

# 检查 sync_test_v2 数据库
tables = ['insert_delay_8s', 'delete_delay_8s', 'update_delay_8s', 'permanent_issue']

class FakeLog:
    def write(self, text): print(text, end='')
    def flush(self): pass

log_file = FakeLog()
mismatched_tables = []

print("\n阶段1: 初次检查（数据应该不匹配）")
print("="*70)

for table in tables:
    print(f"\n[{table}]")
    
    schema_match, _ = compare_schemas(client1, client2, 'sync_test_v2', table)
    if not schema_match:
        continue
    
    columns = get_columns(client1, 'sync_test_v2', table)
    pk_str = get_primary_key(client1, 'sync_test_v2', table)
    pk_cols = [c.strip().strip('`') for c in pk_str.split(',')] if pk_str else columns
    
    order_by = f' ORDER BY {pk_str}' if pk_str else ''
    cols_str = ', '.join([f'`{c}`' for c in columns])
    
    query = f'SELECT {cols_str} FROM sync_test_v2.{table}{order_by}'
    rows1 = client1.query(query).result_rows
    rows2 = client2.query(query).result_rows
    
    # 转字典
    dict1 = {tuple([r[columns.index(c)] for c in pk_cols]): r for r in rows1}
    dict2 = {tuple([r[columns.index(c)] for c in pk_cols]): r for r in rows2}
    
    all_pks = sorted(set(dict1.keys()) | set(dict2.keys()))
    mismatched = []
    
    for pk in all_pks:
        r1, r2 = dict1.get(pk), dict2.get(pk)
        if r1 is None:
            mismatched.append({'type': 'missing_in_1', 'pk': list(pk), 'row1': None, 'row2': r2})
            print(f"  ⚠️  主键{pk}: 实例1缺失")
        elif r2 is None:
            mismatched.append({'type': 'missing_in_2', 'pk': list(pk), 'row1': r1, 'row2': None})
            print(f"  ⚠️  主键{pk}: 实例2缺失")
        elif r1 != r2:
            mismatched.append({'type': 'different', 'pk': list(pk), 'row1': r1, 'row2': r2})
            print(f"  ⚠️  主键{pk}: 数据不同")
    
    if mismatched:
        print(f"  📊 初次检查: {len(mismatched)} 行不匹配")
        mismatched_tables.append({
            'database': 'sync_test_v2',
            'table': table,
            'reason': 'data_mismatch',
            'rows': [{'row_num': i+1, 'type': m['type'], 'pk_values': m['pk'], 
                     'row1': m['row1'], 'row2': m['row2']} for i, m in enumerate(mismatched)],
            'primary_key_cols': pk_cols,
            'all_columns': columns
        })
    else:
        print(f"  ✅ 数据匹配")

print(f"\n初次检查汇总: {len(mismatched_tables)} 个表有不匹配")

# 重新检查
if mismatched_tables:
    print("\n" + "="*70)
    print("阶段2: 重新检查（等待8秒，数据应该已同步）")
    print("="*70)
    
    confirmed = []
    for tbl in mismatched_tables:
        result = recheck_table_mismatches(client1, client2, tbl, log_file, wait_time=8)
        if result:
            confirmed.append(result)
    
    print("\n" + "="*70)
    print("最终结果")
    print("="*70)
    print(f"初次不匹配: {len(mismatched_tables)} 个表")
    print(f"确认不匹配: {len(confirmed)} 个表")
    
    if len(confirmed) == 1 and confirmed[0]['table'] == 'permanent_issue':
        print("\n✅ 测试通过!")
        print("  - insert_delay_8s: 已同步 ✅")
        print("  - delete_delay_8s: 已同步 ✅")
        print("  - update_delay_8s: 已同步 ✅")
        print("  - permanent_issue: 确认不匹配 ✅ (真实问题)")
    else:
        print("\n⚠️  测试结果:")
        for c in confirmed:
            print(f"  - {c['table']}: 仍不匹配")
SCRIPT
```

### 预期结果

**阶段1 (初次检查，T+0~2秒)**:
```
[insert_delay_8s]
  ⚠️  主键(3,): 实例2缺失
  ⚠️  主键(4,): 实例2缺失
  ⚠️  主键(5,): 实例2缺失
  📊 初次检查: 3 行不匹配

[delete_delay_8s]
  ⚠️  主键(3,): 数据不同
  📊 初次检查: 1 行不匹配

[update_delay_8s]
  ⚠️  主键(2,): 数据不同
  📊 初次检查: 1 行不匹配

[permanent_issue]
  ⚠️  主键(1,): 实例2缺失
  ⚠️  主键(2,): 实例2缺失
  📊 初次检查: 2 行不匹配
```

**阶段2 (重新检查，等待8秒后，T+10秒)**:
```
重新检查: sync_test_v2.insert_delay_8s
  ⏳ 等待 8 秒...
  ✅ 所有不匹配已解决 (副本已同步)

重新检查: sync_test_v2.delete_delay_8s
  ⏳ 等待 8 秒...
  ✅ 所有不匹配已解决 (副本已同步)

重新检查: sync_test_v2.update_delay_8s
  ⏳ 等待 8 秒...
  ✅ 所有不匹配已解决 (副本已同步)

重新检查: sync_test_v2.permanent_issue
  ⏳ 等待 8 秒...
  ❌ 确认 2 行仍不匹配 (真实问题)
```

**最终结果**:
```
✅ 测试通过!
  - insert_delay_8s: 已同步 ✅
  - delete_delay_8s: 已同步 ✅
  - update_delay_8s: 已同步 ✅
  - permanent_issue: 确认不匹配 ✅ (真实问题)
```

---

## 🎉 测试成功标准

- [ ] 初次检查检测到4个表不匹配
- [ ] 重新检查后，3个表显示"已同步"（临时延迟）
- [ ] 1个表显示"仍不匹配"（真实问题）
- [ ] 脚本正确区分了临时延迟和真实数据丢失

---

## 🧹 清理
```bash
docker-compose -f docker-compose-clickhouse-test.yml down -v
```

---

## 💡 关键点

1. **时间至关重要**: 必须在设置数据后**立即**运行检查，不要等待
2. **延迟设置**: 8秒延迟 > 5秒初次扫描，< 8秒等待 + 5秒初次扫描
3. **重新检查机制**: 这是脚本的核心价值，能区分临时问题和真实问题

这个测试证明了脚本在生产环境中的实用价值！

