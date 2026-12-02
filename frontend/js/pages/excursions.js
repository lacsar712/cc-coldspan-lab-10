/* 冷链跨段 · 超温事件 */
(function () {
  CS.bindPage({
    active: 'excursions',
    apiBase: '/api/excursions',
    preferredKeys: ['id', 'box_code', 'peak_c', 'threshold_c', 'status', 'opened_at'],
    formMap: {
      peak_c: (v) => Number(v),
      threshold_c: (v) => Number(v),
    },
  });
})();
