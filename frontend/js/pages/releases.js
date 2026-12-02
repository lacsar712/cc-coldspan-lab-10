/* 冷链跨段 · 放行证 */
(function () {
  CS.bindPage({
    active: 'releases',
    apiBase: '/api/releases',
    preferredKeys: ['id', 'cert_no', 'box_code', 'cert_kind', 'status', 'issued_at'],
    formMap: {

    },
  });
})();
