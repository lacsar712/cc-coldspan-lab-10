/* 冷链跨段 · 廊道名册 */
(function () {
  CS.bindPage({
    active: 'lanes',
    apiBase: '/api/lanes',
    preferredKeys: ['id', 'lane_code', 'zone_name', 'temp_set_c', 'status', 'note'],
    formMap: {
      temp_set_c: (v) => Number(v),
    },
  });
})();
