#!/usr/bin/env python3
"""
ClickHouse 一致性检查 - 改进的副本同步延迟测试
关键改进：延迟时间设置为8秒，确保初次检查时数据未同步，重新检查时已同步
"""

import clickhouse_connect
import time
from datetime import datetime
import threading
import sys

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

def setup_improved_sync_test():
    print("="*80)
    print("ClickHouse 副本同步延迟测试 - 改进版")
    print("="*80)
    print("\n关键参数:")
    print("  - 延迟时间: 8秒")
    print("  - 初次检查: 立即执行（此时数据未同步）")
    print("  - 重新检查: 5秒后执行（总共>8秒，数据已同步）")
    print("="*80)
    
    client1 = wait_for_clickhouse(CLIENT1_CONFIG)
    client2 = wait_for_clickhouse(CLIENT2_CONFIG)
    
    print("\n✅ 连接成功")
    
    # 清理
    print("🧹 清理旧数据...")
    for client in [client1, client2]:
        try:
            client.command('DROP DATABASE IF EXISTS sync_test_v2')
            client.command('CREATE DATABASE sync_test_v2')
        except:
            pass
    
    # =========================================================================
    # 场景1: 新增操作延迟（8秒后同步）
    # =========================================================================
    print("\n" + "="*80)
    print("场景1: 新增操作延迟（8秒）")
    print("="*80)
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE sync_test_v2.insert_delay_8s (
                id UInt32,
                name String,
                value Int32
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 实例1: 立即插入5行
    data_all = [(i, f'user_{i}', i * 100) for i in range(1, 6)]
    client1.insert('sync_test_v2.insert_delay_8s', data_all, 
                   column_names=['id', 'name', 'value'])
    print("  ✅ 实例1: 已插入5行")
    
    # 实例2: 只插入前2行
    client2.insert('sync_test_v2.insert_delay_8s', data_all[:2], 
                   column_names=['id', 'name', 'value'])
    print("  ✅ 实例2: 只插入2行（缺3行）")
    
    # 启动延迟插入线程（8秒后）
    def delayed_insert_8s():
        print("      ⏰ 延迟线程启动: 将在8秒后插入剩余3行...")
        time.sleep(8)
        client2.insert('sync_test_v2.insert_delay_8s', data_all[2:], 
                      column_names=['id', 'name', 'value'])
        print("      ✅ [8秒后] 延迟插入完成: 实例2现在有全部5行")
    
    thread1 = threading.Thread(target=delayed_insert_8s, daemon=True)
    thread1.start()
    
    # =========================================================================
    # 场景2: 删除操作延迟（8秒后同步）
    # =========================================================================
    print("\n" + "="*80)
    print("场景2: 删除操作延迟（8秒）")
    print("="*80)
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE sync_test_v2.delete_delay_8s (
                id UInt32,
                status String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 两个实例都插入5行
    data_full = [(i, 'active') for i in range(1, 6)]
    for client in [client1, client2]:
        client.insert('sync_test_v2.delete_delay_8s', data_full, 
                     column_names=['id', 'status'])
    print("  ✅ 两实例都插入5行")
    
    # 实例1: 立即删除id=3
    client1.command('DELETE FROM sync_test_v2.delete_delay_8s WHERE id = 3')
    print("  ✅ 实例1: 已删除id=3")
    print("  ⏳ 实例2: 还保留id=3（8秒后删除）")
    
    # 延迟删除线程
    def delayed_delete_8s():
        print("      ⏰ 延迟线程启动: 将在8秒后删除id=3...")
        time.sleep(8)
        client2.command('DELETE FROM sync_test_v2.delete_delay_8s WHERE id = 3')
        print("      ✅ [8秒后] 延迟删除完成: 实例2也删除了id=3")
    
    thread2 = threading.Thread(target=delayed_delete_8s, daemon=True)
    thread2.start()
    
    # =========================================================================
    # 场景3: 更新操作延迟（8秒后同步）
    # =========================================================================
    print("\n" + "="*80)
    print("场景3: 更新操作延迟（8秒）")
    print("="*80)
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE sync_test_v2.update_delay_8s (
                id UInt32,
                status String,
                count Int32
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    # 两实例都插入初始数据
    initial = [(1, 'pending', 0), (2, 'pending', 0), (3, 'pending', 0)]
    for client in [client1, client2]:
        client.insert('sync_test_v2.update_delay_8s', initial,
                     column_names=['id', 'status', 'count'])
    print("  ✅ 两实例都插入初始数据")
    
    # 实例1: 立即更新id=2
    client1.command('ALTER TABLE sync_test_v2.update_delay_8s DELETE WHERE id = 2')
    time.sleep(0.1)
    client1.insert('sync_test_v2.update_delay_8s', [(2, 'completed', 100)],
                   column_names=['id', 'status', 'count'])
    print("  ✅ 实例1: 已更新id=2为'completed'")
    print("  ⏳ 实例2: 还是'pending'（8秒后更新）")
    
    # 延迟更新线程
    def delayed_update_8s():
        print("      ⏰ 延迟线程启动: 将在8秒后更新id=2...")
        time.sleep(8)
        client2.command('ALTER TABLE sync_test_v2.update_delay_8s DELETE WHERE id = 2')
        time.sleep(0.1)
        client2.insert('sync_test_v2.update_delay_8s', [(2, 'completed', 100)],
                      column_names=['id', 'status', 'count'])
        print("      ✅ [8秒后] 延迟更新完成: 实例2也更新了id=2")
    
    thread3 = threading.Thread(target=delayed_update_8s, daemon=True)
    thread3.start()
    
    # =========================================================================
    # 场景4: 永久不一致（对照组）
    # =========================================================================
    print("\n" + "="*80)
    print("场景4: 永久不一致（对照组）")
    print("="*80)
    
    for client in [client1, client2]:
        client.command('''
            CREATE TABLE sync_test_v2.permanent_issue (
                id UInt32,
                data String
            ) ENGINE = MergeTree() ORDER BY id
        ''')
    
    client1.insert('sync_test_v2.permanent_issue', 
                   [(1, 'lost_data'), (2, 'another_lost')],
                   column_names=['id', 'data'])
    print("  ✅ 实例1: 有2行数据")
    print("  ❌ 实例2: 永久缺失（不会同步）")
    
    print("\n" + "="*80)
    print("✅ 测试数据设置完成!")
    print("="*80)
    print("\n⏰ 时间线:")
    print("  T+0s: 数据设置完成，场景1-3有不匹配")
    print("  T+1s: 建议立即运行检查脚本 → 初次检查应发现不匹配")
    print("  T+8s: 延迟操作完成 → 场景1-3数据已同步")
    print("  T+6s (检查+5s等待): 重新检查 → 应显示'已同步'")
    print("\n💡 请立即运行: python3 clickhouse_local_test.py")
    print("   (不要等待，立即运行！)")
    
    print("\n⏳ 延迟线程运行中，等待完成...")
    for thread in [thread1, thread2, thread3]:
        thread.join()
    
    print("\n✅ 所有延迟操作已完成")

if __name__ == "__main__":
    try:
        setup_improved_sync_test()
    except Exception as e:
        print(f"\n❌ 错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

