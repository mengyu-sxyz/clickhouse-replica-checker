#!/usr/bin/env python3
"""
ClickHouse 一致性检查 - 生产环境边界场景测试
重点测试P0级别的关键场景
"""

import clickhouse_connect
import time
from datetime import datetime, date
import sys
import random
import string

CLIENT1_CONFIG = {'host': 'localhost', 'port': 8123, 'username': 'default', 'password': ''}
CLIENT2_CONFIG = {'host': 'localhost', 'port': 8124, 'username': 'default', 'password': ''}

def wait_for_clickhouse(config, max_retries=30):
    for i in range(max_retries):
        try:
            client = clickhouse_connect.get_client(**config)
            client.query('SELECT 1')
            return client
        except:
            if i < max_retries - 1:
                time.sleep(2)
    raise Exception(f"❌ ClickHouse (端口 {config['port']}) 启动超时")

def setup_production_edge_tests():
    print("="*80)
    print("ClickHouse 一致性检查 - 生产环境边界场景测试")
    print("="*80)
    
    client1 = wait_for_clickhouse(CLIENT1_CONFIG)
    client2 = wait_for_clickhouse(CLIENT2_CONFIG)
    
    print("✅ 连接成功")
    
    # 清理
    print("\n🧹 清理旧数据...")
    for client in [client1, client2]:
        try:
            client.command('DROP DATABASE IF EXISTS prod_edge_test')
            client.command('CREATE DATABASE prod_edge_test')
        except:
            pass
    
    test_count = 0
    
    # =========================================================================
    # P0-1: NULL vs 空字符串（生产环境常见陷阱）
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-1: NULL vs 空字符串")
    print("="*80)
    print("  场景: Nullable列中，NULL和空字符串是不同的值")
    print("  重要性: ⭐️⭐️⭐️⭐️⭐️ 生产环境经常混淆")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.null_vs_empty (
                id UInt32,
                nullable_str Nullable(String),
                regular_str String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 实例1: NULL
    client1.command('''
        INSERT INTO prod_edge_test.null_vs_empty VALUES 
        (1, NULL, 'not_null'),
        (2, '', 'empty_string'),
        (3, 'normal', 'normal')
    ''')
    
    # 实例2: 空字符串（错误地当成NULL）
    client2.command('''
        INSERT INTO prod_edge_test.null_vs_empty VALUES 
        (1, '', 'not_null'),
        (2, '', 'empty_string'),
        (3, 'normal', 'normal')
    ''')
    
    print("  ✅ 实例1: id=1是NULL")
    print("  ❌ 实例2: id=1是空字符串（应该检测到不匹配）")
    
    # =========================================================================
    # P0-2: 浮点精度差异
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-2: 浮点精度差异")
    print("="*80)
    print("  场景: Float类型的精度问题")
    print("  重要性: ⭐️⭐️⭐️⭐️ 可能导致误报")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.float_precision (
                id UInt32,
                float32_val Float32,
                float64_val Float64
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 两个实例插入相同的浮点数
    for client in [client1, client2]:
        client.command('''
            INSERT INTO prod_edge_test.float_precision VALUES 
            (1, 0.1, 0.1),
            (2, 3.14159265359, 3.14159265358979323846),
            (3, 1e-10, 1e-10),
            (4, 0.1 + 0.2, 0.3)
        ''')
    
    print("  ✅ 两实例插入相同的浮点数（应该匹配）")
    
    # =========================================================================
    # P0-3: Array类型
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-3: Array类型")
    print("="*80)
    print("  场景: 数组数据的比较")
    print("  重要性: ⭐️⭐️⭐️⭐️⭐️ 常用类型")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.array_type (
                id UInt32,
                tags Array(String),
                numbers Array(Int32)
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 实例1和2数据一致
    array_data = [
        (1, ['tag1', 'tag2', 'tag3'], [1, 2, 3]),
        (2, [], []),  # 空数组
        (3, ['single'], [100]),
    ]
    
    for client in [client1, client2]:
        client.insert('prod_edge_test.array_type', array_data,
                     column_names=['id', 'tags', 'numbers'])
    
    print("  ✅ 两实例插入相同的数组数据（应该匹配）")
    
    # 实例1多一行（数组不同）
    client1.insert('prod_edge_test.array_type', 
                   [(4, ['a', 'b'], [10, 20])],
                   column_names=['id', 'tags', 'numbers'])
    client2.insert('prod_edge_test.array_type',
                   [(4, ['a', 'c'], [10, 30])],  # 数组内容不同
                   column_names=['id', 'tags', 'numbers'])
    
    print("  ⚠️  id=4的数组内容不同（应该检测到）")
    
    # =========================================================================
    # P0-4: 大表测试（10万行）
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-4: 大表测试（10万行）")
    print("="*80)
    print("  场景: 测试Keyset分页在大数据量下的稳定性")
    print("  重要性: ⭐️⭐️⭐️⭐️⭐️ 生产环境必须")
    print("  ⏳ 这可能需要30-60秒...")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.large_table (
                id UInt32,
                user_id UInt32,
                event_name String,
                created_at DateTime
            ) ENGINE = MergeTree() ORDER BY (id, user_id)
        ''')
    
    # 批量插入10万行（两个实例相同）
    batch_size = 10000
    total_rows = 100000
    
    print(f"  📊 开始插入 {total_rows:,} 行数据...")
    start_time = time.time()
    
    for i in range(0, total_rows, batch_size):
        data = [
            (
                j,
                j % 1000,  # user_id
                f'event_{j % 10}',
                datetime(2024, 1, 1, 0, 0, 0)
            )
            for j in range(i, min(i + batch_size, total_rows))
        ]
        
        for client in [client1, client2]:
            client.insert('prod_edge_test.large_table', data,
                         column_names=['id', 'user_id', 'event_name', 'created_at'])
        
        if (i // batch_size + 1) % 5 == 0:
            progress = (i + batch_size) / total_rows * 100
            print(f"  📈 进度: {progress:.0f}% ({i + batch_size:,}/{total_rows:,} 行)")
    
    elapsed = time.time() - start_time
    print(f"  ✅ 插入完成，耗时 {elapsed:.1f} 秒")
    
    # 在中间位置制造一个不匹配（id=50000）
    client1.command('ALTER TABLE prod_edge_test.large_table DELETE WHERE id = 50000')
    print("  ⚠️  实例1删除了 id=50000（在中间位置，测试分页）")
    
    # =========================================================================
    # P0-5: 复合主键且包含重复值
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-5: 复合主键包含重复值")
    print("="*80)
    print("  场景: 复合主键的第一列有重复值")
    print("  重要性: ⭐️⭐️⭐️⭐️ 测试分页边界")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.composite_pk_dup (
                region String,
                user_id UInt32,
                order_id UInt32,
                amount Decimal(10, 2)
            ) ENGINE = MergeTree() ORDER BY (region, user_id, order_id)
        ''')
    
    # 同一个region有多个用户
    dup_data = []
    for region in ['US', 'EU', 'ASIA']:
        for user_id in range(1, 101):  # 每个region 100个用户
            for order_id in range(1, 4):  # 每个用户3个订单
                dup_data.append((region, user_id, order_id, round(random.uniform(10, 1000), 2)))
    
    for client in [client1, client2]:
        client.insert('prod_edge_test.composite_pk_dup', dup_data,
                     column_names=['region', 'user_id', 'order_id', 'amount'])
    
    print(f"  ✅ 插入 {len(dup_data)} 行（3个region × 100用户 × 3订单）")
    
    # 制造一个不匹配
    client1.command('''
        ALTER TABLE prod_edge_test.composite_pk_dup 
        DELETE WHERE region = 'EU' AND user_id = 50 AND order_id = 2
    ''')
    print("  ⚠️  实例1删除了 (EU, 50, 2)，测试在重复值中查找缺失")
    
    # =========================================================================
    # P0-6: 超长字符串
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-6: 超长字符串")
    print("="*80)
    print("  场景: 接近限制的长字符串")
    print("  重要性: ⭐️⭐️⭐️ 测试内存和性能")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.long_string (
                id UInt32,
                short_text String,
                long_text String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 生成超长字符串（1MB）
    long_str = 'x' * (1024 * 1024)  # 1MB
    
    for client in [client1, client2]:
        client.insert('prod_edge_test.long_string',
                     [(1, 'short', long_str), (2, 'normal', 'text')],
                     column_names=['id', 'short_text', 'long_text'])
    
    print(f"  ✅ 插入1MB长度字符串（应该匹配）")
    
    # =========================================================================
    # P0-7: 各种语言字符
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-7: 多语言字符")
    print("="*80)
    print("  场景: 各种语言和特殊Unicode字符")
    print("  重要性: ⭐️⭐️⭐️⭐️ 国际化应用")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.multilang (
                id UInt32,
                lang String,
                text String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    multilang_data = [
        (1, 'chinese', '中文测试数据'),
        (2, 'japanese', '日本語テスト'),
        (3, 'korean', '한국어 테스트'),
        (4, 'russian', 'Русский тест'),
        (5, 'arabic', 'اختبار عربي'),
        (6, 'emoji', '😀🎉✅❌⚠️🔥'),
        (7, 'mixed', 'Mixed中文English日本語'),
        (8, 'rtl', 'Right-to-Left: العربية'),
    ]
    
    for client in [client1, client2]:
        client.insert('prod_edge_test.multilang', multilang_data,
                     column_names=['id', 'lang', 'text'])
    
    print("  ✅ 插入多语言数据（应该匹配）")
    
    # =========================================================================
    # P0-8: DateTime与时区
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-8: DateTime时区")
    print("="*80)
    print("  场景: DateTime类型的时区处理")
    print("  重要性: ⭐️⭐️⭐️⭐️ 跨时区应用")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.datetime_tz (
                id UInt32,
                dt DateTime,
                dt64 DateTime64(3)
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    dt_data = [
        (1, datetime(2024, 1, 1, 0, 0, 0), datetime(2024, 1, 1, 0, 0, 0, 123000)),
        (2, datetime(2024, 6, 15, 12, 30, 45), datetime(2024, 6, 15, 12, 30, 45, 999000)),
    ]
    
    for client in [client1, client2]:
        client.insert('prod_edge_test.datetime_tz', dt_data,
                     column_names=['id', 'dt', 'dt64'])
    
    print("  ✅ 插入DateTime数据（应该匹配）")
    
    # =========================================================================
    # P0-9: Map类型
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-9: Map类型")
    print("="*80)
    print("  场景: Map类型的数据比较")
    print("  重要性: ⭐️⭐️⭐️⭐️ 常用于存储JSON")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.map_type (
                id UInt32,
                properties Map(String, String)
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # ClickHouse Map 插入格式
    for client in [client1, client2]:
        client.command('''
            INSERT INTO prod_edge_test.map_type VALUES 
            (1, {'key1': 'value1', 'key2': 'value2'}),
            (2, {'color': 'red', 'size': 'large'}),
            (3, {})
        ''')
    
    print("  ✅ 插入Map数据（应该匹配）")
    
    # =========================================================================
    # P0-10: 表名/列名特殊字符
    # =========================================================================
    test_count += 1
    print(f"\n{'='*80}")
    print(f"[{test_count}] P0-10: 表名列名包含特殊字符")
    print("="*80)
    print("  场景: 测试反引号处理")
    print("  重要性: ⭐️⭐️⭐️ 避免SQL注入和语法错误")
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE prod_edge_test.`table-with-dash` (
                `id` UInt32,
                `column with space` String,
                `select` String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    for client in [client1, client2]:
        client.command('''
            INSERT INTO prod_edge_test.`table-with-dash` VALUES 
            (1, 'space value', 'reserved keyword'),
            (2, 'another', 'value')
        ''')
    
    print("  ✅ 创建并插入特殊表名/列名（应该匹配）")
    
    print("\n" + "="*80)
    print(f"✅ 生产环境边界测试数据生成完成! 共 {test_count} 个场景")
    print("="*80)
    
    print("\n📊 测试场景汇总:")
    print("  P0-1: NULL vs 空字符串（应检测到1行不匹配）")
    print("  P0-2: 浮点精度（应该匹配）")
    print("  P0-3: Array类型（应检测到1行数组不同）")
    print("  P0-4: 大表10万行（应检测到1行缺失在中间位置）")
    print("  P0-5: 复合主键重复值（应检测到1行缺失）")
    print("  P0-6: 超长字符串1MB（应该匹配）")
    print("  P0-7: 多语言字符（应该匹配）")
    print("  P0-8: DateTime时区（应该匹配）")
    print("  P0-9: Map类型（应该匹配）")
    print("  P0-10: 特殊表名列名（应该匹配）")
    
    print("\n现在可以运行一致性检查脚本: python3 clickhouse_local_test.py")

if __name__ == "__main__":
    try:
        setup_production_edge_tests()
    except Exception as e:
        print(f"\n❌ 错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

