#!/usr/bin/env python3
"""
ClickHouse Kubernetes 副本一致性检查脚本
用于检查 K8s 中两个 ClickHouse 实例的数据一致性
"""

import clickhouse_connect
import time
import datetime
import subprocess
import threading
import sys
import signal

# =============================================================================
# 配置区域 - 请根据实际情况修改
# =============================================================================

# K8s 配置
K8S_NAMESPACE = "clickhouse"
K8S_CONTEXT = "sentio-sea"
CONTAINER_NAME = "clickhouse"

# ClickHouse 实例配置
INSTANCE_1 = {
    'name': 'test-clickhouse-test-part-a-0-0-0',  # Pod 名称
    'port': 8123,  # ClickHouse HTTP protocol 端口
    'local_port': 9100,  # 本地转发端口
}

INSTANCE_2 = {
    'name': 'test-clickhouse-test-part-a-0-1-0',  # Pod 名称
    'port': 8123,  # ClickHouse HTTP protocol 端口
    'local_port': 9101,  # 本地转发端口
}

# ClickHouse 连接配置（如果需要认证）
CLICKHOUSE_USER = "default"
CLICKHOUSE_PASSWORD = ""  # 留空如果没有密码

# =============================================================================
# Port-forward 管理
# =============================================================================

port_forward_processes = []

def start_port_forward(pod_name, namespace, context, remote_port, local_port):
    """启动 kubectl port-forward"""
    cmd = [
        'kubectl', 'port-forward',
        f'pod/{pod_name}',
        f'{local_port}:{remote_port}',
        '-n', namespace,
        '--context', context
    ]
    
    print(f"🔗 启动端口转发: {pod_name}:{remote_port} -> localhost:{local_port}")
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        port_forward_processes.append(process)
        
        # 等待端口转发建立（简单延迟）
        time.sleep(3)
        
        # 检查进程是否还在运行
        if process.poll() is not None:
            stdout, stderr = process.communicate()
            print(f"❌ 端口转发启动失败: {stderr}")
            return None
            
        print(f"✅ 端口转发已建立")
        return process
    except Exception as e:
        print(f"❌ 启动端口转发失败: {e}")
        return None

def cleanup_port_forwards():
    """清理所有端口转发进程"""
    print("\n🧹 清理端口转发...")
    for process in port_forward_processes:
        if process.poll() is None:  # 进程还在运行
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
    print("✅ 端口转发已清理")

def signal_handler(sig, frame):
    """处理 Ctrl+C 信号"""
    print("\n\n⚠️  收到中断信号，正在清理...")
    cleanup_port_forwards()
    sys.exit(0)

# 注册信号处理器
signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

# =============================================================================
# ClickHouse 辅助函数
# =============================================================================

# Define system databases to exclude
system_databases = {'system', 'INFORMATION_SCHEMA', 'information_schema'}

# Define table engines to skip (non-replicated tables)
skip_engines = {'Distributed', 'View', 'MaterializedView', 'Dictionary', 'Memory', 'Buffer'}

def get_table_engine(client, database, table):
    """Get the engine type of a table"""
    try:
        query = f"SELECT engine FROM system.tables WHERE database = '{database}' AND name = '{table}'"
        result = client.query(query)
        if result.result_rows:
            return result.result_rows[0][0]
    except:
        pass
    return None

def get_primary_key(client, database, table):
    """Get the primary key columns of a table"""
    try:
        query = f"SELECT primary_key FROM system.tables WHERE database = '{database}' AND name = '{table}'"
        result = client.query(query)
        if result.result_rows and result.result_rows[0][0]:
            return result.result_rows[0][0]
    except:
        pass
    return None

def get_columns(client, database, table):
    """Get all column names in order"""
    try:
        query = f"SELECT name FROM system.columns WHERE database = '{database}' AND table = '{table}' ORDER BY position"
        result = client.query(query)
        return [row[0] for row in result.result_rows]
    except:
        return []

def get_table_schema(client, database, table):
    """Get complete table schema including column names, types, and attributes"""
    try:
        query = f"""
        SELECT 
            name,
            type,
            default_kind,
            default_expression,
            comment,
            is_in_partition_key,
            is_in_sorting_key,
            is_in_primary_key
        FROM system.columns 
        WHERE database = '{database}' AND table = '{table}' 
        ORDER BY position
        """
        result = client.query(query)
        return result.result_rows
    except Exception as e:
        return None

def compare_schemas(client1, client2, database, table):
    """Compare table schemas between two instances"""
    schema1 = get_table_schema(client1, database, table)
    schema2 = get_table_schema(client2, database, table)
    
    if schema1 is None or schema2 is None:
        return False, "无法获取Schema信息"
    
    if len(schema1) != len(schema2):
        return False, f"列数不同: 实例1有{len(schema1)}列, 实例2有{len(schema2)}列"
    
    mismatches = []
    for i, (col1, col2) in enumerate(zip(schema1, schema2)):
        col_name1, col_type1 = col1[0], col1[1]
        col_name2, col_type2 = col2[0], col2[1]
        
        if col_name1 != col_name2:
            mismatches.append(f"第{i+1}列名称不同: '{col_name1}' vs '{col_name2}'")
        elif col_type1 != col_type2:
            mismatches.append(f"列'{col_name1}'类型不同: '{col_type1}' vs '{col_type2}'")
        elif col1 != col2:
            # Check other attributes
            mismatches.append(f"列'{col_name1}'属性不同")
    
    if mismatches:
        return False, "; ".join(mismatches)
    
    return True, "Schema一致"

def find_row_by_primary_key(client, database, table, primary_key_cols, pk_values, all_columns):
    """Try to find a row by its primary key values"""
    try:
        # Build WHERE clause for primary key
        where_conditions = []
        for col, val in zip(primary_key_cols, pk_values):
            if val is None:
                where_conditions.append(f"`{col}` IS NULL")
            elif isinstance(val, str):
                # Escape single quotes in strings
                escaped_val = val.replace("'", "\\'")
                where_conditions.append(f"`{col}` = '{escaped_val}'")
            else:
                where_conditions.append(f"`{col}` = {val}")
        
        where_clause = " AND ".join(where_conditions)
        columns_str = ', '.join([f'`{col}`' for col in all_columns])
        
        query = f"SELECT {columns_str} FROM `{database}`.`{table}` WHERE {where_clause}"
        result = client.query(query)
        
        if result.result_rows:
            return result.result_rows[0]
        return None
    except Exception as e:
        return None

def recheck_missing_row(client, database, table, row_info, primary_key_cols, all_columns, instance_name, log_file):
    """重新检查缺失的行"""
    row_num = row_info['row_num']
    pk_values = row_info['pk_values']
    expected_row = row_info.get('row2' if 'row2' in row_info and row_info['row2'] else 'row1')
    
    # 尝试找到这一行
    found_row = find_row_by_primary_key(client, database, table, primary_key_cols, pk_values, all_columns)
    
    if found_row is None:
        # 仍然缺失
        print(f"    ❌ 第 {row_num} 行: 仍缺失在{instance_name}")
        log_file.write(f"    第 {row_num} 行: 仍缺失在{instance_name} (主键: {pk_values})\n")
        return False, row_info
    else:
        # 找到了，检查数据是否匹配
        if found_row == expected_row:
            print(f"    ✅ 第 {row_num} 行: 已同步")
            log_file.write(f"    第 {row_num} 行: 已同步\n")
            return True, None
        else:
            print(f"    ⚠️  第 {row_num} 行: 已存在但数据不同")
            log_file.write(f"    第 {row_num} 行: 已存在但数据不同\n")
            return False, row_info

def recheck_different_row(client1, client2, database, table, row_info, primary_key_cols, all_columns, log_file):
    """重新检查数据不同的行"""
    row_num = row_info['row_num']
    pk_values = row_info['pk_values']
    
    # 重新获取两边的数据
    row1_new = find_row_by_primary_key(client1, database, table, primary_key_cols, pk_values, all_columns)
    row2_new = find_row_by_primary_key(client2, database, table, primary_key_cols, pk_values, all_columns)
    
    # 判断情况
    if row1_new is None and row2_new is None:
        # 双方都删除了
        print(f"    ✅ 第 {row_num} 行: 双方都已删除")
        log_file.write(f"    第 {row_num} 行: 双方都已删除\n")
        return True, None
    
    elif row1_new is None:
        # 实例1删除了，实例2还在
        print(f"    ❌ 第 {row_num} 行: 实例1已删除，实例2仍存在")
        log_file.write(f"    第 {row_num} 行: 实例1已删除，实例2仍存在\n")
        return False, row_info
    
    elif row2_new is None:
        # 实例2删除了，实例1还在
        print(f"    ❌ 第 {row_num} 行: 实例2已删除，实例1仍存在")
        log_file.write(f"    第 {row_num} 行: 实例2已删除，实例1仍存在\n")
        return False, row_info
    
    elif row1_new == row2_new:
        # 数据已经同步
        print(f"    ✅ 第 {row_num} 行: 数据已同步")
        log_file.write(f"    第 {row_num} 行: 数据已同步\n")
        return True, None
    
    else:
        # 数据仍然不匹配
        print(f"    ❌ 第 {row_num} 行: 数据仍不匹配")
        log_file.write(f"    第 {row_num} 行: 数据仍不匹配\n")
        return False, row_info

def recheck_single_row(client1, client2, database, table, row_info, primary_key_cols, all_columns, log_file):
    """重新检查单个不匹配的行"""
    mismatch_type = row_info['type']
    
    try:
        if mismatch_type == 'missing_in_instance1':
            return recheck_missing_row(client1, database, table, row_info, primary_key_cols, all_columns, '实例1', log_file)
        
        elif mismatch_type == 'missing_in_instance2':
            return recheck_missing_row(client2, database, table, row_info, primary_key_cols, all_columns, '实例2', log_file)
        
        elif mismatch_type in ['completely_different', 'partially_different']:
            return recheck_different_row(client1, client2, database, table, row_info, primary_key_cols, all_columns, log_file)
        
        else:
            # 未知类型
            return False, row_info
    
    except Exception as e:
        row_num = row_info['row_num']
        print(f"    ❌ 第 {row_num} 行: 重新检查时出错: {e}")
        log_file.write(f"    第 {row_num} 行: 重新检查时出错: {e}\n")
        return False, row_info

def recheck_table_mismatches(client1, client2, table_info, log_file, wait_time=5):
    """重新检查一个表的所有不匹配行"""
    database = table_info['database']
    table = table_info['table']
    reason = table_info['reason']
    mismatched_rows = table_info.get('rows', [])
    
    print(f"\n重新检查: {database}.{table} (原因: {reason})")
    log_file.write(f"\n重新检查: {database}.{table} (原因: {reason})\n")
    
    # 跳过 Schema/引擎问题（这些是真实问题，不需要重新检查）
    if reason in ['schema_mismatch', 'engine_mismatch', 'error']:
        print(f"  ⚠️  跳过重新检查 (Schema/引擎问题或错误)")
        log_file.write(f"  跳过重新检查 (Schema/引擎问题或错误)\n")
        return table_info
    
    # 没有不匹配行，跳过
    if len(mismatched_rows) == 0:
        return None
    
    # 等待副本同步
    print(f"  ⏳ 等待 {wait_time} 秒以等待副本同步...")
    log_file.write(f"  等待 {wait_time} 秒以等待副本同步...\n")
    time.sleep(wait_time)
    
    # 重新检查每一行
    primary_key_cols = table_info.get('primary_key_cols', [])
    all_columns = table_info.get('all_columns', [])
    still_mismatched_rows = []
    
    print(f"  重新检查 {len(mismatched_rows)} 行...")
    log_file.write(f"  重新检查 {len(mismatched_rows)} 行...\n")
    
    for row_info in mismatched_rows:
        is_resolved, updated_row_info = recheck_single_row(
            client1, client2, database, table, row_info, 
            primary_key_cols, all_columns, log_file
        )
        
        if not is_resolved and updated_row_info:
            still_mismatched_rows.append(updated_row_info)
    
    # 更新结果
    if len(still_mismatched_rows) > 0:
        table_info['rows'] = still_mismatched_rows
        table_info['details'] = f"{len(still_mismatched_rows)} 行确认不匹配"
        
        # 分类统计
        missing_in_1 = sum(1 for r in still_mismatched_rows if r['type'] == 'missing_in_instance1')
        missing_in_2 = sum(1 for r in still_mismatched_rows if r['type'] == 'missing_in_instance2')
        completely_diff = sum(1 for r in still_mismatched_rows if r['type'] == 'completely_different')
        partially_diff = sum(1 for r in still_mismatched_rows if r['type'] == 'partially_different')
        
        fail_msg = f"  ❌ 确认 {len(still_mismatched_rows)} 行仍不匹配:"
        fail_msg += f"\n    - 实例1缺失: {missing_in_1} 行"
        fail_msg += f"\n    - 实例2缺失: {missing_in_2} 行"
        fail_msg += f"\n    - 完全不同: {completely_diff} 行"
        fail_msg += f"\n    - 部分不同: {partially_diff} 行"
        print(fail_msg)
        log_file.write(fail_msg + "\n")
        
        return table_info
    else:
        success_msg = f"  ✅ 所有不匹配已解决 (副本已同步)"
        print(success_msg)
        log_file.write(success_msg + "\n")
        return None

def compare_row_counts(client1, client2, database, table):
    """Compare total row counts between two tables"""
    try:
        count1 = client1.query(f'SELECT count() FROM `{database}`.`{table}`').result_rows[0][0]
        count2 = client2.query(f'SELECT count() FROM `{database}`.`{table}`').result_rows[0][0]
        return count1, count2, count1 == count2
    except Exception as e:
        return None, None, None

def compare_by_checksum(client1, client2, database, table):
    """Fast comparison using hash checksum"""
    try:
        query = f'SELECT sum(cityHash64(*)) as checksum FROM `{database}`.`{table}`'
        hash1 = client1.query(query).result_rows[0][0]
        hash2 = client2.query(query).result_rows[0][0]
        return hash1, hash2, hash1 == hash2
    except Exception as e:
        return None, None, None

# =============================================================================
# 主程序
# =============================================================================

def main():
    print("="*70)
    print("ClickHouse Kubernetes 副本一致性检查")
    print("="*70)
    print(f"实例 1: {INSTANCE_1['name']}")
    print(f"实例 2: {INSTANCE_2['name']}")
    print(f"命名空间: {K8S_NAMESPACE}")
    print(f"上下文: {K8S_CONTEXT}")
    print("="*70)
    
    # 启动端口转发
    pf1 = start_port_forward(
        INSTANCE_1['name'],
        K8S_NAMESPACE,
        K8S_CONTEXT,
        INSTANCE_1['port'],
        INSTANCE_1['local_port']
    )
    
    pf2 = start_port_forward(
        INSTANCE_2['name'],
        K8S_NAMESPACE,
        K8S_CONTEXT,
        INSTANCE_2['port'],
        INSTANCE_2['local_port']
    )
    
    if not pf1 or not pf2:
        print("❌ 无法建立端口转发，退出")
        cleanup_port_forwards()
        sys.exit(1)
    
    print("\n" + "="*70)
    
    try:
        # 连接到 ClickHouse
        print(f"📡 连接到 ClickHouse 实例...")
        
        client1_config = {
            'host': 'localhost',
            'port': INSTANCE_1['local_port'],
            'username': CLICKHOUSE_USER,
        }
        if CLICKHOUSE_PASSWORD:
            client1_config['password'] = CLICKHOUSE_PASSWORD
        
        client2_config = {
            'host': 'localhost',
            'port': INSTANCE_2['local_port'],
            'username': CLICKHOUSE_USER,
        }
        if CLICKHOUSE_PASSWORD:
            client2_config['password'] = CLICKHOUSE_PASSWORD
        
        client1 = clickhouse_connect.get_client(**client1_config)
        client2 = clickhouse_connect.get_client(**client2_config)
        
        # 测试连接
        version1 = client1.query('SELECT version()').result_rows[0][0]
        version2 = client2.query('SELECT version()').result_rows[0][0]
        
        print(f"✅ 实例 1 连接成功 (版本: {version1})")
        print(f"✅ 实例 2 连接成功 (版本: {version2})")
        
        # Open log file
        log_filename = f"clickhouse_k8s_comparison_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        log_file = open(log_filename, 'w', encoding='utf-8')
        
        # Write header to log file
        log_file.write(f"ClickHouse Kubernetes 副本一致性检查报告\n")
        log_file.write(f"{'='*70}\n")
        log_file.write(f"开始时间: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        log_file.write(f"实例 1: {INSTANCE_1['name']} (localhost:{INSTANCE_1['local_port']})\n")
        log_file.write(f"实例 2: {INSTANCE_2['name']} (localhost:{INSTANCE_2['local_port']})\n")
        log_file.write(f"命名空间: {K8S_NAMESPACE}\n")
        log_file.write(f"上下文: {K8S_CONTEXT}\n")
        log_file.write(f"ClickHouse 版本 1: {version1}\n")
        log_file.write(f"ClickHouse 版本 2: {version2}\n")
        log_file.write(f"\n")
        
        # Get databases from both clients
        result1 = client1.query('SHOW DATABASES')
        databases1 = [row[0] for row in result1.result_rows if row[0] not in system_databases]
        
        result2 = client2.query('SHOW DATABASES')
        databases2 = [row[0] for row in result2.result_rows if row[0] not in system_databases]
        
        # Find common databases
        common_databases = set(databases1) & set(databases2)
        
        print(f"\n📊 找到 {len(common_databases)} 个共同数据库")
        print("="*70)
        
        log_file.write(f"找到 {len(common_databases)} 个共同数据库: {', '.join(sorted(common_databases))}\n")
        log_file.write("="*70 + "\n")
        
        # Statistics
        total_tables = 0
        skipped_tables = 0
        mismatched_tables = []
        
        for database in sorted(common_databases):
            # Get tables from both clients for this database
            tables_result1 = client1.query(f'SHOW TABLES FROM `{database}`')
            tables1 = set(row[0] for row in tables_result1.result_rows)
            
            tables_result2 = client2.query(f'SHOW TABLES FROM `{database}`')
            tables2 = set(row[0] for row in tables_result2.result_rows)
            
            # Find common tables
            common_tables = tables1 & tables2
            
            for table in sorted(common_tables):
                total_tables += 1
                print(f"\n[{total_tables}] 数据库: {database}, 表: {table}")
                log_file.write(f"\n[{total_tables}] 数据库: {database}, 表: {table}\n")
                
                # Check table engine from both instances
                engine1 = get_table_engine(client1, database, table)
                engine2 = get_table_engine(client2, database, table)
                
                # Check if engines are different
                if engine1 != engine2:
                    error_msg = f"  ❌ 表引擎不匹配: 实例1={engine1}, 实例2={engine2}"
                    print(error_msg)
                    log_file.write(error_msg + "\n")
                    mismatched_tables.append({
                        'database': database,
                        'table': table,
                        'reason': 'engine_mismatch',
                        'details': f"实例1引擎={engine1}, 实例2引擎={engine2}",
                        'rows': []
                    })
                    continue
                
                log_file.write(f"  引擎: {engine1}\n")
                
                # Skip if both engines should be skipped
                if engine1 and any(skip_eng in engine1 for skip_eng in skip_engines):
                    skip_msg = f"  ⏭️  跳过: {engine1} 引擎 (非副本表)"
                    print(skip_msg)
                    log_file.write(skip_msg + "\n")
                    skipped_tables += 1
                    continue
                
                try:
                    # Step 1: Compare schemas first
                    print(f"  🔍 对比 Schema...")
                    log_file.write(f"  对比 Schema...\n")
                    schema_match, schema_msg = compare_schemas(client1, client2, database, table)
                    
                    if not schema_match:
                        error_msg = f"  ❌ Schema 不匹配: {schema_msg}"
                        print(error_msg)
                        log_file.write(error_msg + "\n")
                        mismatched_tables.append({
                            'database': database,
                            'table': table,
                            'reason': 'schema_mismatch',
                            'details': schema_msg,
                            'rows': []
                        })
                        continue
                    
                    print(f"  ✅ {schema_msg}")
                    log_file.write(f"  {schema_msg}\n")
                    
                    # Step 2: Get columns and primary key
                    columns = get_columns(client1, database, table)
                    if not columns:
                        error_msg = f"  ❌ 错误: 无法获取列信息"
                        print(error_msg)
                        log_file.write(error_msg + "\n")
                        mismatched_tables.append({
                            'database': database,
                            'table': table,
                            'reason': 'error',
                            'details': '无法获取列信息',
                            'rows': []
                        })
                        continue
                    
                    # Get primary key for ordering and row identification
                    primary_key_str = get_primary_key(client1, database, table)
                    if primary_key_str:
                        # Parse primary key columns (handle expressions like "col1, col2")
                        primary_key_cols = [col.strip().strip('`') for col in primary_key_str.split(',')]
                        order_by_clause = f" ORDER BY {primary_key_str}"
                        print(f"  🔑 使用主键排序: {primary_key_str}")
                        log_file.write(f"  使用主键排序: {primary_key_str}\n")
                    else:
                        # Use all columns for ordering if no primary key
                        primary_key_cols = columns
                        columns_str_for_order = ', '.join([f'`{col}`' for col in columns])
                        order_by_clause = f" ORDER BY {columns_str_for_order}"
                        print(f"  ⚠️  无主键，使用所有列排序")
                        log_file.write(f"  无主键，使用所有列排序\n")
                    
                    # Build SELECT clause
                    columns_str = ', '.join([f'`{col}`' for col in columns])
                    
                    # Step 3: Detailed row-by-row comparison in batches
                    batch_size = 1000
                    batch_num = 1
                    mismatched_rows = []  # Store mismatched row details
                    total_compared = 0
                    last_pk_values = None  # For keyset pagination
                    
                    print(f"  🔄 开始逐行对比 (批次大小: {batch_size})...")
                    log_file.write(f"  开始逐行对比 (批次大小: {batch_size})...\n")
                    
                    while True:
                        # Build query with keyset pagination for better performance
                        if last_pk_values is None:
                            # First batch
                            query = f'SELECT {columns_str} FROM `{database}`.`{table}`{order_by_clause} LIMIT {batch_size}'
                        else:
                            # Subsequent batches: use WHERE clause based on last primary key values
                            where_conditions = []
                            pk_cols = primary_key_cols if primary_key_cols else columns
                            
                            # Build composite key comparison for proper ordering
                            # For multiple columns, we need: (col1 > val1) OR (col1 = val1 AND col2 > val2) OR ...
                            for i in range(len(pk_cols)):
                                conditions = []
                                for j in range(i):
                                    col = pk_cols[j]
                                    val = last_pk_values[j]
                                    if val is None:
                                        conditions.append(f"`{col}` IS NULL")
                                    elif isinstance(val, str):
                                        escaped_val = val.replace("'", "\\'")
                                        conditions.append(f"`{col}` = '{escaped_val}'")
                                    else:
                                        conditions.append(f"`{col}` = {val}")
                                
                                col = pk_cols[i]
                                val = last_pk_values[i]
                                if val is None:
                                    conditions.append(f"`{col}` IS NOT NULL")
                                elif isinstance(val, str):
                                    escaped_val = val.replace("'", "\\'")
                                    conditions.append(f"`{col}` > '{escaped_val}'")
                                else:
                                    conditions.append(f"`{col}` > {val}")
                                
                                if conditions:
                                    where_conditions.append('(' + ' AND '.join(conditions) + ')')
                            
                            where_clause = ' OR '.join(where_conditions) if where_conditions else '1=1'
                            query = f'SELECT {columns_str} FROM `{database}`.`{table}` WHERE {where_clause}{order_by_clause} LIMIT {batch_size}'
                        
                        data_result1 = client1.query(query)
                        data_result2 = client2.query(query)
                        
                        rows1 = data_result1.result_rows
                        rows2 = data_result2.result_rows
                        
                        # If both are empty, we've reached the end
                        if len(rows1) == 0 and len(rows2) == 0:
                            break
                        
                        # Convert rows to dictionaries indexed by primary key for accurate comparison
                        # This prevents misalignment issues when rows are missing
                        rows1_dict = {}
                        for row in rows1:
                            pk_values = tuple([row[columns.index(pk_col)] for pk_col in primary_key_cols])
                            rows1_dict[pk_values] = row
                        
                        rows2_dict = {}
                        for row in rows2:
                            pk_values = tuple([row[columns.index(pk_col)] for pk_col in primary_key_cols])
                            rows2_dict[pk_values] = row
                        
                        # Get all primary keys from both instances
                        all_pks = sorted(set(rows1_dict.keys()) | set(rows2_dict.keys()))
                        
                        # Compare each row by primary key
                        for pk_values in all_pks:
                            total_compared += 1
                            row_num = total_compared
                            
                            row1 = rows1_dict.get(pk_values)
                            row2 = rows2_dict.get(pk_values)
                            
                            if row1 is None:
                                # Row exists in instance2 but not in instance1
                                mismatched_rows.append({
                                    'row_num': row_num,
                                    'type': 'missing_in_instance1',
                                    'pk_values': list(pk_values),
                                    'row1': None,
                                    'row2': row2
                                })
                                print(f"    ⚠️  主键 {pk_values}: 实例1缺失此行")
                                log_file.write(f"    主键 {pk_values}: 实例1缺失此行\n")
                                
                            elif row2 is None:
                                # Row exists in instance1 but not in instance2
                                mismatched_rows.append({
                                    'row_num': row_num,
                                    'type': 'missing_in_instance2',
                                    'pk_values': list(pk_values),
                                    'row1': row1,
                                    'row2': None
                                })
                                print(f"    ⚠️  主键 {pk_values}: 实例2缺失此行")
                                log_file.write(f"    主键 {pk_values}: 实例2缺失此行\n")
                                
                            elif row1 != row2:
                                # Rows exist in both but are different
                                # Check if entire row is different or just some columns
                                diff_columns = []
                                same_columns = []
                                for col_idx, (val1, val2) in enumerate(zip(row1, row2)):
                                    if val1 != val2:
                                        diff_columns.append({
                                            'name': columns[col_idx],
                                            'value1': val1,
                                            'value2': val2
                                        })
                                    else:
                                        same_columns.append(columns[col_idx])
                                
                                if len(same_columns) == 0:
                                    # Entire row is different - might be insert/delete race
                                    mismatch_type = 'completely_different'
                                    print(f"    ❌ 主键 {pk_values}: 完全不同 (可能是增删操作延迟)")
                                    log_file.write(f"    主键 {pk_values}: 完全不同\n")
                                else:
                                    # Partial difference - likely update race
                                    mismatch_type = 'partially_different'
                                    print(f"    ⚠️  主键 {pk_values}: 部分列不同 ({len(diff_columns)}/{len(columns)} 列不同, 可能是更新操作延迟)")
                                    log_file.write(f"    主键 {pk_values}: 部分列不同\n")
                                    log_file.write(f"      不同的列: {', '.join([c['name'] for c in diff_columns])}\n")
                                
                                mismatched_rows.append({
                                    'row_num': row_num,
                                    'type': mismatch_type,
                                    'pk_values': list(pk_values),
                                    'row1': row1,
                                    'row2': row2,
                                    'diff_columns': diff_columns,
                                    'same_columns': same_columns
                                })
                        
                        # Progress update
                        if batch_num % 10 == 0:
                            print(f"  📈 已比较 {total_compared:,} 行...")
                        
                        # If we got less than batch_size rows from both, we've reached the end
                        if len(rows1) < batch_size and len(rows2) < batch_size:
                            break
                        
                        # Update last primary key values for next batch (keyset pagination)
                        # Use the row with data (prefer rows1, fallback to rows2)
                        last_row = rows1[-1] if len(rows1) > 0 else (rows2[-1] if len(rows2) > 0 else None)
                        if last_row:
                            pk_cols = primary_key_cols if primary_key_cols else columns
                            last_pk_values = [last_row[columns.index(pk_col)] for pk_col in pk_cols]
                        
                        batch_num += 1
                    
                    # Summary for this table
                    if len(mismatched_rows) == 0:
                        success_msg = f"  ✅ 数据完全匹配 (共比较 {total_compared:,} 行)"
                        print(success_msg)
                        log_file.write(success_msg + "\n")
                    else:
                        # Categorize mismatches
                        missing_in_1 = sum(1 for r in mismatched_rows if r['type'] == 'missing_in_instance1')
                        missing_in_2 = sum(1 for r in mismatched_rows if r['type'] == 'missing_in_instance2')
                        completely_diff = sum(1 for r in mismatched_rows if r['type'] == 'completely_different')
                        partially_diff = sum(1 for r in mismatched_rows if r['type'] == 'partially_different')
                        
                        summary_msg = f"  ⚠️  发现 {len(mismatched_rows)} 行不匹配:"
                        summary_msg += f"\n    - 实例1缺失: {missing_in_1} 行"
                        summary_msg += f"\n    - 实例2缺失: {missing_in_2} 行"
                        summary_msg += f"\n    - 完全不同: {completely_diff} 行 (可能是增删延迟)"
                        summary_msg += f"\n    - 部分不同: {partially_diff} 行 (可能是更新延迟)"
                        print(summary_msg)
                        log_file.write(summary_msg + "\n")
                        
                        mismatched_tables.append({
                            'database': database,
                            'table': table,
                            'reason': 'data_mismatch',
                            'details': f"{len(mismatched_rows)} 行不匹配",
                            'rows': mismatched_rows,
                            'primary_key_cols': primary_key_cols,
                            'all_columns': columns
                        })
                        
                except Exception as e:
                    error_msg = f"  ❌ 比较表时出错: {e}"
                    print(error_msg)
                    log_file.write(error_msg + "\n")
                    mismatched_tables.append({
                        'database': database,
                        'table': table,
                        'reason': 'error',
                        'details': str(e),
                        'rows': []
                    })
        
        # Second pass - recheck mismatched rows
        confirmed_mismatches = []
        if mismatched_tables:
            print(f"\n{'='*70}")
            print(f"🔄 重新检查 {len(mismatched_tables)} 个有问题的表:")
            print("="*70)
            log_file.write(f"\n{'='*70}\n")
            log_file.write(f"重新检查 {len(mismatched_tables)} 个有问题的表:\n")
            log_file.write("="*70 + "\n")
            
            for table_info in mismatched_tables:
                result = recheck_table_mismatches(client1, client2, table_info, log_file, wait_time=5)
                if result is not None:
                    confirmed_mismatches.append(result)
        
        # Write summary
        end_time = datetime.datetime.now()
        start_time_str = log_filename.split('_')[-2] + '_' + log_filename.split('_')[-1].replace('.log', '')
        start_time = datetime.datetime.strptime(start_time_str, '%Y%m%d_%H%M%S')
        duration = end_time - start_time
        
        summary = f"\n{'='*70}\n"
        summary += f"检查汇总:\n"
        summary += f"{'='*70}\n"
        summary += f"结束时间: {end_time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        summary += f"耗时: {duration}\n"
        summary += f"检查的表总数: {total_tables}\n"
        summary += f"跳过的表 (非副本表): {skipped_tables}\n"
        summary += f"数据匹配的表: {total_tables - skipped_tables - len(confirmed_mismatches)}\n"
        summary += f"初次检测到的不匹配: {len(mismatched_tables)}\n"
        summary += f"确认的不匹配表: {len(confirmed_mismatches)}\n"
        
        if confirmed_mismatches:
            summary += f"\n不匹配的表详情:\n"
            summary += f"{'-'*70}\n"
            for table_info in confirmed_mismatches:
                db = table_info['database']
                tbl = table_info['table']
                reason = table_info['reason']
                details = table_info.get('details', '')
                num_rows = len(table_info.get('rows', []))
                
                if reason == 'data_mismatch':
                    summary += f"  - {db}.{tbl}: {num_rows} 行数据不匹配 ({details})\n"
                elif reason == 'schema_mismatch':
                    summary += f"  - {db}.{tbl}: Schema不匹配 ({details})\n"
                elif reason == 'engine_mismatch':
                    summary += f"  - {db}.{tbl}: 表引擎不匹配 ({details})\n"
                else:
                    summary += f"  - {db}.{tbl}: {reason} ({details})\n"
        
        print(summary)
        log_file.write(summary)
        log_file.close()
        
        print(f"\n{'='*70}")
        print(f"✅ 比较完成!")
        print(f"📄 详细日志已写入: {log_filename}")
        
        # Final result
        if confirmed_mismatches:
            print(f"⚠️  警告: {len(confirmed_mismatches)} 个表确认存在不匹配!")
            return 1
        else:
            print(f"✅ 所有副本数据一致!")
            return 0
            
    except Exception as e:
        print(f"\n❌ 发生错误: {e}")
        import traceback
        traceback.print_exc()
        return 1
    finally:
        # Clean up port forwards
        cleanup_port_forwards()

if __name__ == "__main__":
    try:
        exit_code = main()
        sys.exit(exit_code)
    except KeyboardInterrupt:
        print("\n\n⚠️  用户中断")
        cleanup_port_forwards()
        sys.exit(1)