/* 全站公共脚本：导航交互与 CSRF 帮助函数（无第三方依赖） */
(function () {
    'use strict';

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrfToken = csrfMeta ? csrfMeta.content : '';

    /**
     * 供页面脚本调用：为同源 fetch/XHR 请求附加 CSRF 请求头。
     * 页面内的 <meta name="csrf-token"> 由 base.html 统一输出。
     */
    window.HB = window.HB || {};
    window.HB.csrfToken = function () {
        return csrfToken;
    };
    window.HB.csrfHeaders = function (extra) {
        var headers = Object.assign({ 'X-CSRF-Token': csrfToken }, extra || {});
        return headers;
    };
    window.HB.escapeHtml = function (value) {
        return String(value == null ? '' : value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    };

    document.addEventListener('DOMContentLoaded', function () {
        var navItems = document.querySelectorAll('.nav-menu li.has-dropdown');
        var isTouching = false;
        var touchStartX = 0;
        var touchStartY = 0;

        function isTapEvent(e) {
            if (!e.touches || e.touches.length === 0) return true;
            var touch = e.touches[0];
            return Math.abs(touch.clientX - touchStartX) < 5 && Math.abs(touch.clientY - touchStartY) < 5;
        }

        document.addEventListener('touchstart', function (e) {
            if (e.touches.length === 1) {
                touchStartX = e.touches[0].clientX;
                touchStartY = e.touches[0].clientY;
                isTouching = true;
            }
        }, { passive: true });

        document.addEventListener('touchend', function () {
            isTouching = false;
        }, { passive: true });

        function closeAll() {
            navItems.forEach(function (item) { item.classList.remove('active'); });
        }

        navItems.forEach(function (item) {
            var link = item.querySelector('a');
            if (!link) return;

            link.addEventListener('click', function (e) {
                if (window.innerWidth > 768) return;
                e.preventDefault();
                e.stopPropagation();
                if (isTouching && !isTapEvent(e)) return;
                var wasActive = item.classList.contains('active');
                closeAll();
                if (!wasActive) item.classList.add('active');
            });

            var dropdown = item.querySelector('.dropdown');
            if (dropdown) {
                dropdown.addEventListener('click', function (e) { e.stopPropagation(); });
            }
        });

        document.addEventListener('click', function (e) {
            if (window.innerWidth > 768) return;
            if (e.target.closest && e.target.closest('.nav-menu')) return;
            closeAll();
        });

        window.addEventListener('resize', function () {
            if (window.innerWidth > 768) closeAll();
        });
    });
})();
