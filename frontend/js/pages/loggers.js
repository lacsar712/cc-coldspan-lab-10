/* 冷链跨段 · 记录仪绑箱 */
(function () {
  CS.bindPage({
    active: 'loggers',
    apiBase: '/api/loggers',
    preferredKeys: ['id', 'box_code', 'logger_no', 'status', 'bound_at'],
    formMap: {

    },
  });
})();
