# TX-free 源码夹具

三个函数均取自 openwrt/mt76 `8ff5a5a13ace9dc7156bd53644243b30d9ef7df9` 的 `mt7996/mac.c`。原生 TXFREE 已在截断时使用 `break`。完整源码链另由 `tests/test_native_fixes.py` 回放。

- 原始文件 SHA-256：`03652de0242925df0265963e823b57967a530ab012da5a083269c7ae4d808bad`
- TXFREE 函数 SHA-256：`aa8cec19addb5ca8fee0bd8b178e886dfeb48fb6681381eb68e5dc40a6eb5cf6`
- queue_rx_skb 函数 SHA-256：`e1d19981b1aa97e90e94633fa88d002b78b8ab9dd457d77b9117015a06f7dc76`
- rx_check 函数 SHA-256：`8ca542bea25ff041c32d92f122a3fd5b7f9d13fe2043b5b4108eb1aa58eaef00`
- 原文件许可：BSD-3-Clause-Clear；Copyright (C) 2022 MediaTek Inc.

测试在私有目录拼接原始函数并零 fuzz 应用实际 `913`，逐一检查唯一允许的差异：最小 8 字节头、完整 4 字节 info/ver7 扩展 word、截断时保留 `WARN_ON_ONCE` 并 `break`、TXFREE 分片 skb 经 `pskb_may_pull` 成功后才解析。反向归一化后仍要求与原 TXFREE 夹具逐字节相等；两个接收入口均在读取首个 descriptor word 前验长；skb 首字 pull 成功后重取指针，失败即释放并返回。队列函数另对 TXFREE 完整 pull，保留 WED bypass、失败时的 skb 消费及其它分支。没有更改 token ownership，也不引入超时回收。

属于源码契约验证，不编译或执行内核 C，不等于 skb 分配失败、DMA、固件构建或硬件测试。
