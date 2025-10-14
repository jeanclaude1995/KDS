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
        kds_vals = []
        for o in orders:
            try:
                kds_vals.append({'pos_order_id': o.id, 'state': 'ordered'})
            except Exception:
                # be resilient, do not break POS creation
                pass
        if kds_vals:
            try:
                self.env['kds.order'].create(kds_vals)
            except Exception:
                # swallow to avoid impacting POS
                pass
        return orders