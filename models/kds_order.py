from odoo import api, fields, models

class KDSOrder(models.Model):
    _name = 'kds.order'
    _description = 'KDS Order'
    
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
    
    def _send_bus_update(self, data):
        # send a bus notification so frontends can react
        self.env['bus.bus'].sendone('kds_channel', data)
    
    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        for rec in recs:
            rec._send_bus_update({
                'event': 'kds_created',
                'kds_id': rec.id,
                'pos_order_id': rec.pos_order_id.id,
                'state': rec.state,
            })
        return recs
    
    def write(self, vals):
        res = super().write(vals)
        for rec in self:
            if 'state' in vals:
                if rec.state == 'cooking' and not rec.cooking_at:
                    rec.cooking_at = fields.Datetime.now()
                if rec.state == 'completed' and not rec.completed_at:
                    rec.completed_at = fields.Datetime.now()
                if rec.state == 'served' and not rec.served_at:
                    rec.served_at = fields.Datetime.now()
                rec._send_bus_update({
                    'event': 'kds_updated',
                    'kds_id': rec.id,
                    'pos_order_id': rec.pos_order_id.id,
                    'state': rec.state,
                })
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