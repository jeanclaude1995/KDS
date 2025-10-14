from odoo import api, fields, models

class KDSOrder(models.Model):
    _name = 'kds.order'
    _description = 'KDS Order'
    _order = 'created_at desc'
    
    pos_order_id = fields.Many2one('pos.order', string='POS Order',
                                  required=True, ondelete='cascade', index=True)
    name = fields.Char(related='pos_order_id.name', readonly=True)
    state = fields.Selection([
        ('ordered', 'Ordered'),
        ('cooking', 'Cooking'),
        ('completed', 'Completed'),
        ('served', 'Served')
    ], string='KDS State', default='ordered', index=True)
    created_at = fields.Datetime(default=fields.Datetime.now)
    cooking_at = fields.Datetime()
    completed_at = fields.Datetime()
    served_at = fields.Datetime()
    selected_items = fields.Text(string='Selected Items', help='JSON string of selected item IDs', default='[]')
    
    # Track which specific order lines this KDS order contains
    line_ids = fields.Many2many('pos.order.line', string='Order Lines',
                                help='Specific order lines included in this KDS order')
    
    # Odoo automatically creates write_date, but we reference it here for clarity
    write_date = fields.Datetime(string='Last Updated', readonly=True)
    
    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        # write_date is automatically updated by Odoo
        # Frontend polling will detect the new record
        return recs
    
    def write(self, vals):
        res = super().write(vals)
        for rec in self:
            # Update timestamp fields based on state
            if 'state' in vals:
                if rec.state == 'cooking' and not rec.cooking_at:
                    rec.cooking_at = fields.Datetime.now()
                if rec.state == 'completed' and not rec.completed_at:
                    rec.completed_at = fields.Datetime.now()
                if rec.state == 'served' and not rec.served_at:
                    rec.served_at = fields.Datetime.now()
        # write_date is automatically updated by Odoo
        # Frontend polling will detect the changes
        return res
    
    def action_change_state(self, new_state):
        """Helper method for batch state changes from OWL or controllers."""
        return self.write({'state': new_state})


class PosOrderInherit(models.Model):
    _inherit = 'pos.order'
    
    @api.model_create_multi
    def create(self, vals_list):
        orders = super(PosOrderInherit, self).create(vals_list)
        for o in orders:
            try:
                # Create KDS order with all current lines
                kds_order = self.env['kds.order'].create({
                    'pos_order_id': o.id,
                    'state': 'ordered',
                    'line_ids': [(6, 0, o.lines.ids)]  # Link all lines to this KDS order
                })
            except Exception as e:
                # be resilient, do not break POS creation
                pass
        return orders
    
    def write(self, vals):
        """Override write to update corresponding KDS orders when POS order changes"""
        res = super(PosOrderInherit, self).write(vals)
        # Trigger update on related KDS orders by touching their write_date
        # This ensures the frontend polling detects changes
        try:
            kds_orders = self.env['kds.order'].search([
                ('pos_order_id', 'in', self.ids),
                ('state', '!=', 'served')
            ])
            if kds_orders:
                # Touch the records to update write_date without changing data
                kds_orders.write({})
        except Exception:
            # Don't break POS operations if KDS update fails
            pass
        return res


class PosOrderLineInherit(models.Model):
    _inherit = 'pos.order.line'
    
    def write(self, vals):
        """Override write to update corresponding KDS orders when order lines change"""
        res = super(PosOrderLineInherit, self).write(vals)
        # Trigger update on related KDS orders
        try:
            order_ids = self.mapped('order_id').ids
            if order_ids:
                kds_orders = self.env['kds.order'].search([
                    ('pos_order_id', 'in', order_ids),
                    ('state', '!=', 'served')
                ])
                if kds_orders:
                    # Touch the records to update write_date
                    kds_orders.write({})
        except Exception:
            # Don't break POS operations if KDS update fails
            pass
        return res
    
    def unlink(self):
        """Override unlink to handle deleted order lines"""
        try:
            # Find KDS orders that contain these lines
            kds_orders = self.env['kds.order'].search([
                ('line_ids', 'in', self.ids),
                ('state', '!=', 'served')
            ])
            
            # Remove these lines from KDS orders before deletion
            for kds_order in kds_orders:
                remaining_lines = kds_order.line_ids - self
                if remaining_lines:
                    # Still have lines, just remove deleted ones
                    kds_order.write({'line_ids': [(6, 0, remaining_lines.ids)]})
                else:
                    # No lines left, mark as served or delete
                    kds_order.write({'state': 'served'})
        except Exception:
            # Don't break POS operations
            pass
        
        return super(PosOrderLineInherit, self).unlink()
    
    @api.model_create_multi
    def create(self, vals_list):
        """Override create to handle new lines being added to orders"""
        lines = super(PosOrderLineInherit, self).create(vals_list)
        
        try:
            # Group lines by order
            lines_by_order = {}
            for line in lines:
                if line.order_id.id not in lines_by_order:
                    lines_by_order[line.order_id.id] = []
                lines_by_order[line.order_id.id].append(line.id)
            
            for order_id, line_ids in lines_by_order.items():
                # Find existing KDS orders for this POS order
                existing_kds_orders = self.env['kds.order'].search([
                    ('pos_order_id', '=', order_id)
                ], order='created_at desc')
                
                if not existing_kds_orders:
                    # No KDS order exists yet (shouldn't happen but handle it)
                    # This will be created by PosOrderInherit.create
                    continue
                
                # Check if the most recent KDS order is still in 'ordered' state
                latest_kds = existing_kds_orders[0]
                
                if latest_kds.state == 'ordered':
                    # Add new lines to the existing 'ordered' KDS order
                    latest_kds.write({
                        'line_ids': [(4, line_id) for line_id in line_ids]
                    })
                else:
                    # Latest KDS order is already cooking/completed/served
                    # Create a NEW KDS order for these new lines
                    pos_order = self.env['pos.order'].browse(order_id)
                    new_kds = self.env['kds.order'].create({
                        'pos_order_id': order_id,
                        'state': 'ordered',
                        'line_ids': [(6, 0, line_ids)]
                    })
                    
        except Exception as e:
            # Don't break POS operations if KDS update fails
            import logging
            _logger = logging.getLogger(__name__)
            _logger.warning(f'KDS order creation failed for new lines: {str(e)}')
            pass
        
        return lines