/* 冷链跨段 · 扣留匣 */
(function () {
  CS.bindPage({
    active: 'holds',
    apiBase: '/api/holds',
    preferredKeys: ['id', 'box_code', 'reason', 'status', 'placed_at'],
    formMap: {

    },
  });
})();
