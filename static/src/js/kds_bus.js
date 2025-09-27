/**
 * KDS Bus subscription: listens to backend notifications and refreshes orders
 * Requires module dependency on 'bus' and Odoo 16/17 bus_service.
 */
odoo.define('kitchen_display.kds_bus', ['@web/core/registry'], function (require) {
    'use strict';

    const { registry } = require('@web/core/registry');
    // no extra deps

    const service = {
        dependencies: ['bus_service'],
        start(env, { bus_service }) {
            // Channel name for KDS updates
            const CHANNEL = 'kds/order_update';

            // Subscribe to our channel
            bus_service.subscribe(CHANNEL, (payload) => {
                try {
                    // Drop duplicate burst notifications by same order id within 1s
                    const now = Date.now();
                    window.__kds_last_payloads = window.__kds_last_payloads || new Map();
                    const key = payload && (payload.pos_reference || payload.name || payload.order_id || 'default');
                    const last = window.__kds_last_payloads.get(key) || 0;
                    if (now - last < 1000) {
                        return; // ignore burst dupes
                    }
                    window.__kds_last_payloads.set(key, now);

                    // For served orders (pos_order_updated with state='done'), we no longer reload the whole screen.
                    // The frontend will handle the state change visually.
                    if (payload && payload.type === 'pos_order_updated' && payload.state === 'done') {
                        // This is a completed order. We can optionally call a specific function here
                        // to move the item to a 'completed' view without a full reload.
                        // For now, we do nothing to prevent it from disappearing.
                    } else {
                        // For other updates, reload to refresh the display
                        if (typeof window.loadOrders === 'function') {
                            window.loadOrders();
                        } else if (window && window.dispatchEvent) {
                            window.dispatchEvent(new CustomEvent('kds:reload'));
                        }
                    }
                } catch (e) {
                    // Silently ignore
                }
            });

            // Ensure connection and subscribe now
            bus_service.addChannel(CHANNEL);
            bus_service.start();

            return {};
        },
    };

    registry.category('services').add('kds_bus_service', service);
});
