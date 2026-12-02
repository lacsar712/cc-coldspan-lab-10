/* 冷链跨段 · 到件收货 */
(function () {
  CS.bindPage({
    active: 'intake',
    apiBase: '/api/intake',
    preferredKeys: ['id', 'lot_no', 'box_code', 'lane_code', 'product_sku', 'qty', 'status'],
    formMap: {
      qty: (v) => Number(v),
    },
  });
})();
