from odoo import models, fields, api
from datetime import datetime

class PosOrder(models.Model):
    _inherit = 'pos.order'

    # Time tracking fields for KDS workflow
    kds_ordered_time = fields.Datetime(string='Ordered Time', help='Time when order first appeared in Ordered section')
    kds_cooking_time = fields.Datetime(string='Cooking Time', help='Time when order moved to Cooking section')
    kds_completed_time = fields.Datetime(string='Completed Time', help='Time when order moved to Completed section')

    # Note: kitchen_state field removed since it's not in the database
    # Status is now determined by item completion status in the note field
    
    def get_display_state(self):
        """Get the display state based on item completion status"""
        all_lines = self.lines
        completed_lines = all_lines.filtered(lambda l: '✅ Completed' in (l.note or ''))
        ready_completed_lines = all_lines.filtered(lambda l: '✅ Ready Completed' in (l.note or ''))
        
        if len(ready_completed_lines) == len(all_lines) and len(all_lines) > 0:
            return 'completed'
        elif len(completed_lines) == len(all_lines) and len(all_lines) > 0:
            return 'ready'
        elif len(completed_lines) > 0:
            return 'cooking'
        else:
            return 'paid'
    
    def update_kds_timestamps(self):
        """Update KDS timestamps based on current order state"""
        current_state = self.get_display_state()
        now = fields.Datetime.now()
        
        # Set ordered time when order first appears (if not already set)
        if not self.kds_ordered_time:
            self.kds_ordered_time = now
        
        # Set cooking time when order moves to cooking state (if not already set)
        if current_state in ['cooking', 'ready', 'completed'] and not self.kds_cooking_time:
            self.kds_cooking_time = now
        
        # Set completed time when order moves to completed state (if not already set)
        if current_state == 'completed' and not self.kds_completed_time:
            self.kds_completed_time = now
    
    def get_display_time(self):
        """Get the appropriate display time based on current state"""
        current_state = self.get_display_state()
        
        if current_state == 'completed' and self.kds_completed_time:
            return self.kds_completed_time
        elif current_state in ['cooking', 'ready'] and self.kds_cooking_time:
            return self.kds_cooking_time
        elif self.kds_ordered_time:
            return self.kds_ordered_time
        else:
            return self.date_order or fields.Datetime.now()
    
    def format_display_time(self):
        """Format the display time as HH:MM"""
        display_time = self.get_display_time()
        if display_time:
            return display_time.strftime('%H:%M')
        return '--:--'
    
    def action_mark_ready(self):
        """Mark order as ready (for compatibility)"""
        # Since kitchen_state field doesn't exist, this is a no-op
        # The ready status is determined by completion status
        return True
    
    def action_start_cooking(self):
        """Start cooking the order (for compatibility)"""
        # Since kitchen_state field doesn't exist, this is a no-op
        # The cooking status is determined by completion status
        return True
    
    def action_mark_served(self):
        """Mark order as served (for compatibility)"""
        # Since kitchen_state field doesn't exist, this is a no-op
        # The served status is determined by completion status
        return True

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        # Notify KDS listeners that orders changed
        for order in orders:
            # Set initial ordered time for new orders
            order.update_kds_timestamps()
            # Broadcast to KDS channel
            self.env['bus.bus']._sendone('kds/order_update', {
                'type': 'pos_order_created',
                'order_id': order.id,
                'pos_reference': getattr(order, 'pos_reference', None),
                'name': order.name,
            })
        return orders

    def write(self, vals):
        res = super().write(vals)
        # Notify on state or lines change to refresh KDS
        notify_fields = {'state', 'lines', 'note'}
        if any(f in vals for f in notify_fields):
            for order in self:
                # Update KDS timestamps when order state changes
                order.update_kds_timestamps()
                self.env['bus.bus']._sendone('kds/order_update', {
                    'type': 'pos_order_updated',
                    'order_id': order.id,
                    'pos_reference': getattr(order, 'pos_reference', None),
                    'name': order.name,
                })
        return res


class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        # Notify KDS for each related order
        for line in lines:
            if line.order_id:
                self.env['bus.bus']._sendone('kds/order_update', {
                    'type': 'pos_order_line_created',
                    'order_id': line.order_id.id,
                    'line_id': line.id,
                    'pos_reference': getattr(line.order_id, 'pos_reference', None),
                    'name': line.order_id.name,
                })
        return lines

    def write(self, vals):
        res = super().write(vals)
        # On changes to notes/qty/product, notify KDS
        notify_fields = {'note', 'qty', 'product_id'}
        if any(f in vals for f in notify_fields):
            for line in self:
                if line.order_id:
                    self.env['bus.bus']._sendone('kds/order_update', {
                        'type': 'pos_order_line_updated',
                        'order_id': line.order_id.id,
                        'line_id': line.id,
                        'pos_reference': getattr(line.order_id, 'pos_reference', None),
                        'name': line.order_id.name,
                    })
        return res