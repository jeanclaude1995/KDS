from . import models
from . import controllers


def post_init_hook(cr, registry):
    """
    Post-initialization hook to migrate existing KDS orders.
    Assigns all POS order lines to existing KDS orders that don't have line_ids set.
    """
    from odoo import api, SUPERUSER_ID
    
    env = api.Environment(cr, SUPERUSER_ID, {})
    
    # Find all KDS orders without line_ids
    kds_orders = env['kds.order'].search([])
    
    for kds_order in kds_orders:
        # If this KDS order doesn't have lines assigned yet
        if not kds_order.line_ids and kds_order.pos_order_id:
            # Assign all lines from the POS order to this KDS order
            kds_order.write({
                'line_ids': [(6, 0, kds_order.pos_order_id.lines.ids)]
            })
    
    # Log the migration
    import logging
    _logger = logging.getLogger(__name__)
    _logger.info(f'KDS Migration: Updated {len(kds_orders)} existing KDS orders with line_ids')