#!/usr/bin/env python3
"""
ClickHouse 一致性检查脚本 - 全面测试数据生成
涵盖所有 P0 和 P1 测试用例
"""

import clickhouse_connect
import time
from datetime import datetime, date
from decimal import Decimal
import uuid

# 连接配置
CLIENT1_CONFIG = {'host': 'localhost', 'port': 8123, 'username': 'default', 'password': ''}
CLIENT2_CONFIG = {'host': 'localhost', 'port': 8124, 'username': 'default', 'password': ''}

def wait_for_clickhouse(config, max_retries=30):
    """等待 ClickHouse 启动"""
    for i in range(max_retries):
        try:
            client = clickhouse_connect.get_client(**config)
            client.query('SELECT 1')
            print(f"✅ ClickHouse (端口 {config['port']}) 已就绪")
            return client
        except:
            print(f"⏳ 等待 ClickHouse (端口 {config['port']}) 启动... ({i+1}/{max_retries})")
            time.sleep(2)
    raise Exception(f"❌ ClickHouse (端口 {config['port']}) 启动超时")

def setup_comprehensive_tests():
    print("="*80)
    print("ClickHouse 一致性检查 - 全面测试数据生成")
    print("="*80)
    
    client1 = wait_for_clickhouse(CLIENT1_CONFIG)
    client2 = wait_for_clickhouse(CLIENT2_CONFIG)
    
    # 清理
    print("\n🧹 清理旧数据...")
    for client in [client1, client2]:
        try:
            client.command('DROP DATABASE IF EXISTS testdb')
            client.command('CREATE DATABASE testdb')
        except:
            pass
    
    test_count = 0
    
    # =========================================================================
    # P0 测试 - 核心功能
    # =========================================================================
    
    print("\n" + "="*80)
    print("P0-1: 数据完全一致测试")
    print("="*80)
    
    # 测试1.1: 空表
    test_count += 1
    print(f"\n[{test_count}] 测试1.1: 空表（0行）")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_empty_table (
                id UInt32,
                name String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    print("  ✅ 两个实例都创建空表")
    
    # 测试1.2: 小表（5行）
    test_count += 1
    print(f"\n[{test_count}] 测试1.2: 小表（5行完全一致）")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_small_table (
                id UInt32,
                name String,
                value Float32
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [(i, f'name_{i}', float(i * 10)) for i in range(1, 6)]
        client.insert('testdb.p0_small_table', data, column_names=['id', 'name', 'value'])
    print("  ✅ 两个实例插入相同的5行数据")
    
    # 测试1.3: 中表（1000行）
    test_count += 1
    print(f"\n[{test_count}] 测试1.3: 中表（1000行完全一致）")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_medium_table (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        batch_size = 100
        for i in range(0, 1000, batch_size):
            data = [(j, f'data_{j}') for j in range(i, min(i + batch_size, 1000))]
            client.insert('testdb.p0_medium_table', data, column_names=['id', 'data'])
    print("  ✅ 两个实例插入相同的1000行数据")
    
    # 测试2.1: 列类型不同
    test_count += 1
    print(f"\n[{test_count}] 测试2.1: Schema不匹配 - 列类型不同")
    client1.command('''
        CREATE TABLE testdb.p0_schema_type_mismatch (
            id UInt32,
            value Int32
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    client2.command('''
        CREATE TABLE testdb.p0_schema_type_mismatch (
            id UInt32,
            value String
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    print("  ✅ 实例1: Int32, 实例2: String")
    
    # 测试2.2: 列数不同
    test_count += 1
    print(f"\n[{test_count}] 测试2.2: Schema不匹配 - 列数不同")
    client1.command('''
        CREATE TABLE testdb.p0_schema_column_count (
            id UInt32,
            name String,
            value Int32
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    client2.command('''
        CREATE TABLE testdb.p0_schema_column_count (
            id UInt32,
            name String,
            value Int32,
            extra1 String,
            extra2 Int32
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    print("  ✅ 实例1: 3列, 实例2: 5列")
    
    # 测试3.1: 表引擎不匹配
    test_count += 1
    print(f"\n[{test_count}] 测试3.1: 表引擎不匹配")
    client1.command('''
        CREATE TABLE testdb.p0_engine_mismatch (
            id UInt32,
            name String
        ) ENGINE = MergeTree() ORDER BY id
    ''')
    client2.command('''
        CREATE TABLE testdb.p0_engine_mismatch (
            id UInt32,
            name String
        ) ENGINE = Memory
    ''')
    print("  ✅ 实例1: MergeTree, 实例2: Memory")
    
    # 测试4.1: 实例1缺失单行
    test_count += 1
    print(f"\n[{test_count}] 测试4.1: 实例1缺失单行")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_missing_row_in1 (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data_instance1 = [(1, 'a'), (2, 'b'), (4, 'd'), (5, 'e')]
    data_instance2 = [(1, 'a'), (2, 'b'), (3, 'c'), (4, 'd'), (5, 'e')]
    client1.insert('testdb.p0_missing_row_in1', data_instance1, column_names=['id', 'data'])
    client2.insert('testdb.p0_missing_row_in1', data_instance2, column_names=['id', 'data'])
    print("  ✅ 实例1缺失 id=3 的行")
    
    # 测试4.4: 实例2缺失单行
    test_count += 1
    print(f"\n[{test_count}] 测试4.4: 实例2缺失单行")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_missing_row_in2 (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data_instance1 = [(1, 'a'), (2, 'b'), (3, 'c'), (4, 'd'), (5, 'e')]
    data_instance2 = [(1, 'a'), (2, 'b'), (4, 'd'), (5, 'e')]
    client1.insert('testdb.p0_missing_row_in2', data_instance1, column_names=['id', 'data'])
    client2.insert('testdb.p0_missing_row_in2', data_instance2, column_names=['id', 'data'])
    print("  ✅ 实例2缺失 id=3 的行")
    
    # 测试5.1: 单列不同
    test_count += 1
    print(f"\n[{test_count}] 测试5.1: 数据部分不同 - 单列")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_single_column_diff (
                id UInt32,
                col1 String,
                col2 String,
                col3 String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data1 = [(1, 'a', 'b', 'c'), (2, 'x', 'y', 'z')]
    data2 = [(1, 'a', 'b', 'c'), (2, 'x', 'DIFFERENT', 'z')]  # col2不同
    client1.insert('testdb.p0_single_column_diff', data1, column_names=['id', 'col1', 'col2', 'col3'])
    client2.insert('testdb.p0_single_column_diff', data2, column_names=['id', 'col1', 'col2', 'col3'])
    print("  ✅ id=2 的行，col2列不同")
    
    # 测试5.2: 多列不同
    test_count += 1
    print(f"\n[{test_count}] 测试5.2: 数据部分不同 - 多列")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_multi_column_diff (
                id UInt32,
                col1 String,
                col2 String,
                col3 String,
                col4 String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data1 = [(1, 'a', 'b', 'c', 'd')]
    data2 = [(1, 'a', 'DIFF1', 'c', 'DIFF2')]  # col2和col4不同
    client1.insert('testdb.p0_multi_column_diff', data1, column_names=['id', 'col1', 'col2', 'col3', 'col4'])
    client2.insert('testdb.p0_multi_column_diff', data2, column_names=['id', 'col1', 'col2', 'col3', 'col4'])
    print("  ✅ id=1 的行，col2和col4不同（部分列不同）")
    
    # 测试6.1: 所有列都不同
    test_count += 1
    print(f"\n[{test_count}] 测试6.1: 数据完全不同 - 所有非主键列")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_all_columns_diff (
                id UInt32,
                col1 String,
                col2 Int32,
                col3 Float32
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data1 = [(1, 'aaa', 100, 1.5)]
    data2 = [(1, 'bbb', 200, 2.5)]  # 所有非主键列都不同
    client1.insert('testdb.p0_all_columns_diff', data1, column_names=['id', 'col1', 'col2', 'col3'])
    client2.insert('testdb.p0_all_columns_diff', data2, column_names=['id', 'col1', 'col2', 'col3'])
    print("  ✅ id=1 的行，所有非主键列都不同")
    
    # 测试8.1: 单列整数主键
    test_count += 1
    print(f"\n[{test_count}] 测试8.1: 单列整数主键")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_single_int_pk (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [(i, f'data_{i}') for i in [1, 10, 100, 1000, 10000]]
        client.insert('testdb.p0_single_int_pk', data, column_names=['id', 'data'])
    print("  ✅ 单列整数主键，测试不同数值")
    
    # 测试8.2: 单列字符串主键
    test_count += 1
    print(f"\n[{test_count}] 测试8.2: 单列字符串主键")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_single_string_pk (
                name String,
                value Int32
            ) ENGINE = MergeTree() ORDER BY name
        ''')
        data = [('alice', 100), ('bob', 200), ('charlie', 300)]
        client.insert('testdb.p0_single_string_pk', data, column_names=['name', 'value'])
    print("  ✅ 单列字符串主键")
    
    # 测试8.3: 复合主键（2列）
    test_count += 1
    print(f"\n[{test_count}] 测试8.3: 复合主键（2列）")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_composite_pk_2 (
                region String,
                user_id UInt32,
                value Int32
            ) ENGINE = MergeTree() ORDER BY (region, user_id)
        ''')
        data = [
            ('us', 1, 100),
            ('us', 2, 200),
            ('eu', 1, 300),
            ('eu', 2, 400),
        ]
        client.insert('testdb.p0_composite_pk_2', data, column_names=['region', 'user_id', 'value'])
    print("  ✅ 复合主键（region, user_id）")
    
    # 测试8.4: 复合主键（3列）
    test_count += 1
    print(f"\n[{test_count}] 测试8.4: 复合主键（3列）")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p0_composite_pk_3 (
                year UInt16,
                month UInt8,
                day UInt8,
                events Int32
            ) ENGINE = MergeTree() ORDER BY (year, month, day)
        ''')
        data = [
            (2024, 1, 1, 100),
            (2024, 1, 2, 150),
            (2024, 2, 1, 200),
        ]
        client.insert('testdb.p0_composite_pk_3', data, column_names=['year', 'month', 'day', 'events'])
    print("  ✅ 复合主键（year, month, day）")
    
    # =========================================================================
    # P1 测试 - 重要功能
    # =========================================================================
    
    print("\n" + "="*80)
    print("P1: 重要功能测试")
    print("="*80)
    
    # 测试7.1: 各种整数类型
    test_count += 1
    print(f"\n[{test_count}] 测试7.1: 多种整数类型")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_int_types (
                id UInt32,
                int8_col Int8,
                int16_col Int16,
                int32_col Int32,
                int64_col Int64,
                uint8_col UInt8,
                uint16_col UInt16,
                uint64_col UInt64
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [(1, 127, 32767, 2147483647, 9223372036854775807, 255, 65535, 18446744073709551615)]
        client.insert('testdb.p1_int_types', data, 
                     column_names=['id', 'int8_col', 'int16_col', 'int32_col', 'int64_col', 
                                  'uint8_col', 'uint16_col', 'uint64_col'])
    print("  ✅ 测试各种整数类型的边界值")
    
    # 测试7.2: 浮点类型
    test_count += 1
    print(f"\n[{test_count}] 测试7.2: 浮点类型")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_float_types (
                id UInt32,
                float32_col Float32,
                float64_col Float64
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [(1, 3.14159, 2.718281828459045)]
        client.insert('testdb.p1_float_types', data, 
                     column_names=['id', 'float32_col', 'float64_col'])
    print("  ✅ 测试Float32和Float64")
    
    # 测试7.4: 日期时间类型
    test_count += 1
    print(f"\n[{test_count}] 测试7.4: 日期时间类型")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_datetime_types (
                id UInt32,
                date_col Date,
                datetime_col DateTime
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [
            (1, date(2024, 1, 1), datetime(2024, 1, 1, 12, 30, 45)),
            (2, date(2024, 12, 31), datetime(2024, 12, 31, 23, 59, 59)),
        ]
        client.insert('testdb.p1_datetime_types', data, 
                     column_names=['id', 'date_col', 'datetime_col'])
    print("  ✅ 测试Date和DateTime类型")
    
    # 测试9.1-9.3: 特殊字符
    test_count += 1
    print(f"\n[{test_count}] 测试9.1-9.3: 特殊字符处理")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_special_chars (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        data = [
            (1, "单引号: It's a test"),
            (2, '双引号: He said "Hello"'),
            (3, "反斜杠: C:\\\\Windows\\\\System32"),
            (4, "换行符:\nNew Line"),
            (5, "制表符:\tTab"),
            (6, "中文: 测试数据"),
            (7, "Emoji: 🎉✅❌"),
        ]
        client.insert('testdb.p1_special_chars', data, column_names=['id', 'data'])
    print("  ✅ 测试特殊字符: 引号、反斜杠、换行、中文、emoji")
    
    # 测试11.1: NULL值
    test_count += 1
    print(f"\n[{test_count}] 测试11.1-11.2: NULL值处理")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_null_values (
                id UInt32,
                nullable_string Nullable(String),
                nullable_int Nullable(Int32)
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        # 使用 None 表示 NULL
        client.command('''
            INSERT INTO testdb.p1_null_values VALUES 
            (1, 'not null', 100),
            (2, NULL, 200),
            (3, 'text', NULL),
            (4, NULL, NULL)
        ''')
    print("  ✅ 测试NULL值在不同列")
    
    # 测试11.2: NULL vs 非NULL不匹配
    test_count += 1
    print(f"\n[{test_count}] 测试11.2: NULL vs 非NULL不匹配")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_null_mismatch (
                id UInt32,
                nullable_col Nullable(String)
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    client1.command("INSERT INTO testdb.p1_null_mismatch VALUES (1, NULL)")
    client2.command("INSERT INTO testdb.p1_null_mismatch VALUES (1, 'not null')")
    print("  ✅ 实例1是NULL，实例2不是NULL")
    
    # 测试14.1-14.3: 跳过特殊表引擎
    test_count += 1
    print(f"\n[{test_count}] 测试14.1: View表应被跳过")
    for client in [client1, client2]:
        # 先创建基础表
        client.command('''
            CREATE TABLE testdb.p1_base_table (
                id UInt32,
                value Int32
            ) ENGINE = MergeTree() ORDER BY id
        ''')
        client.insert('testdb.p1_base_table', [(1, 100)], column_names=['id', 'value'])
        
        # 创建View
        client.command('''
            CREATE VIEW testdb.p1_view_table AS 
            SELECT * FROM testdb.p1_base_table
        ''')
    print("  ✅ 创建View表（应被脚本跳过）")
    
    # 测试4.2: 连续缺失多行
    test_count += 1
    print(f"\n[{test_count}] 测试4.2: 连续缺失多行")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_missing_consecutive (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data1 = [(i, f'data_{i}') for i in range(1, 11) if i not in [5, 6, 7]]
    data2 = [(i, f'data_{i}') for i in range(1, 11)]
    client1.insert('testdb.p1_missing_consecutive', data1, column_names=['id', 'data'])
    client2.insert('testdb.p1_missing_consecutive', data2, column_names=['id', 'data'])
    print("  ✅ 实例1连续缺失 id=5,6,7")
    
    # 测试4.3: 分散缺失多行
    test_count += 1
    print(f"\n[{test_count}] 测试4.3: 分散缺失多行")
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE testdb.p1_missing_scattered (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    data1 = [(i, f'data_{i}') for i in range(1, 11) if i not in [2, 5, 9]]
    data2 = [(i, f'data_{i}') for i in range(1, 11)]
    client1.insert('testdb.p1_missing_scattered', data1, column_names=['id', 'data'])
    client2.insert('testdb.p1_missing_scattered', data2, column_names=['id', 'data'])
    print("  ✅ 实例1分散缺失 id=2,5,9")
    
    print("\n" + "="*80)
    print(f"✅ 测试数据生成完成! 共创建 {test_count} 个测试场景")
    print("="*80)
    
    # 打印测试用例总结
    print("\n测试场景汇总:")
    print("  P0核心测试:")
    print("    1.1 空表 (0行)")
    print("    1.2 小表 (5行)")
    print("    1.3 中表 (1000行)")
    print("    2.1 Schema - 列类型不同")
    print("    2.2 Schema - 列数不同")
    print("    3.1 引擎不匹配")
    print("    4.1 实例1缺失单行")
    print("    4.4 实例2缺失单行")
    print("    5.1 单列数据不同")
    print("    5.2 多列数据不同")
    print("    6.1 所有列不同")
    print("    8.1-8.4 各种主键类型")
    print("\n  P1重要测试:")
    print("    7.1-7.4 各种数据类型")
    print("    9.1-9.3 特殊字符处理")
    print("    11.1-11.2 NULL值处理")
    print("    14.1 View表跳过")
    print("    4.2-4.3 连续/分散缺失")
    print("\n现在可以运行一致性检查脚本了!")

if __name__ == "__main__":
    try:
        setup_comprehensive_tests()
    except Exception as e:
        print(f"\n❌ 错误: {e}")
        import traceback
        traceback.print_exc()

