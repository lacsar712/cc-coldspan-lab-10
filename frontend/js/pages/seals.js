/* 冷链跨段 · 路段铅封 */
(function () {
  CS.bindPage({
    active: 'seals',
    apiBase: '/api/seals',
    preferredKeys: ['id', 'seal_no', 'box_code', 'route_seg', 'status', 'sealed_at'],
    formMap: {

    },
  });
})();
