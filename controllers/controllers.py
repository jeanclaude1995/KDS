from odoo import http
from odoo.http import request
import json

class KDSController(http.Controller):
    
    @http.route('/kds', type='http', auth='public', website=True)
    def kds_dashboard(self, **kwargs):
        """Main KDS dashboard page - standalone"""
        return request.render('kitchen_display.kds_page', {})
    
    @http.route('/kds/get_orders', type='json', auth='public')
    def kds_get_orders(self):
        """Get all active KDS orders with order lines"""
        kds_orders = request.env['kds.order'].sudo().search([('state', '!=', 'served')])
        orders = []
        
        for kds_order in kds_orders:
            # Get order lines - ONLY the lines that belong to this specific KDS order
            order_lines = []
            
            # Use line_ids if available, otherwise fall back to all lines (for backward compatibility)
            if kds_order.line_ids:
                pos_lines = kds_order.line_ids
            elif kds_order.pos_order_id:
                pos_lines = kds_order.pos_order_id.lines
            else:
                pos_lines = []
            
            # Parse qty snapshot to get the qty for this specific KDS order
            import json
            try:
                qty_snapshot = json.loads(kds_order.line_qty_snapshot or '{}')
            except:
                qty_snapshot = {}
            
            for line in pos_lines:
                # Get the qty for THIS KDS order from snapshot
                # If no snapshot exists, use the current line qty (backward compatibility)
                line_id_str = str(line.id)
                display_qty = qty_snapshot.get(line_id_str, line.qty)
                
                # Skip if display_qty is 0 or negative
                if display_qty <= 0:
                    continue
                
                order_lines.append({
                    'id': line.id,
                    'product_name': line.full_product_name or line.product_id.name,
                    'qty': display_qty,  # Use snapshot qty instead of line.qty
                    'price': line.price_unit,
                    'note': line.note or '',
                })
            
            # Parse selected items
            try:
                selected_items = json.loads(kds_order.selected_items or '[]')
            except:
                selected_items = []
            
            # Get additional info from POS order
            table_name = False
            order_number = False
            guest_count = 1
            order_type = 'dine_in'  # Default
            preset_name = False
            
            if kds_order.pos_order_id:
                pos_order = kds_order.pos_order_id
                
                # Get order type from preset
                try:
                    if hasattr(pos_order, 'preset_id') and pos_order.preset_id:
                        preset_name = pos_order.preset_id.name if hasattr(pos_order.preset_id, 'name') else False
                        # Determine type based on preset name
                        if preset_name:
                            preset_lower = preset_name.lower()
                            if 'take' in preset_lower or 'away' in preset_lower:
                                order_type = 'takeaway'
                            elif 'delivery' in preset_lower or 'deliver' in preset_lower:
                                order_type = 'delivery'
                            else:
                                order_type = 'dine_in'
                    # Fallback: check for table - if table exists, it's dine_in
                    elif hasattr(pos_order, 'table_id') and pos_order.table_id:
                        order_type = 'dine_in'
                    # Check if has shipping date - delivery
                    elif hasattr(pos_order, 'shipping_date') and pos_order.shipping_date:
                        order_type = 'delivery'
                    else:
                        # Default to dine_in if table exists, otherwise takeaway
                        order_type = 'dine_in' if (hasattr(pos_order, 'table_id') and pos_order.table_id) else 'takeaway'
                except Exception as e:
                    # On error, check table as fallback
                    order_type = 'dine_in' if (hasattr(pos_order, 'table_id') and pos_order.table_id) else 'dine_in'
                
                # Get table name (from table_id if available)
                if hasattr(pos_order, 'table_id') and pos_order.table_id:
                    try:
                        # Try different possible field names for table
                        if hasattr(pos_order.table_id, 'table_number'):
                            table_name = pos_order.table_id.table_number
                        elif hasattr(pos_order.table_id, 'display_name'):
                            table_name = pos_order.table_id.display_name
                        elif hasattr(pos_order.table_id, 'identifier'):
                            table_name = pos_order.table_id.identifier
                        else:
                            # Fallback to id if no name field exists
                            table_name = 'TABLE ' + str(pos_order.table_id.id)
                    except:
                        table_name = False
                
                # Get order number (from pos_reference or name)
                try:
                    if hasattr(pos_order, 'pos_reference') and pos_order.pos_reference:
                        order_number = pos_order.pos_reference
                    else:
                        order_number = pos_order.name
                except:
                    order_number = '#' + str(pos_order.id)
                
                # Get guest count (from customer_count if available)
                try:
                    if hasattr(pos_order, 'customer_count') and pos_order.customer_count:
                        guest_count = pos_order.customer_count
                except:
                    guest_count = 1
            
            # Get created_at timestamp
            created_at = False
            if kds_order.created_at:
                created_at = kds_order.created_at.isoformat()
            
            # Calculate batch number - count how many KDS orders exist for this POS order
            batch_number = 1
            if kds_order.pos_order_id:
                all_kds_for_pos = request.env['kds.order'].sudo().search([
                    ('pos_order_id', '=', kds_order.pos_order_id.id)
                ], order='created_at asc')
                batch_number = len(all_kds_for_pos)
                # Find this order's position
                for idx, kds in enumerate(all_kds_for_pos, start=1):
                    if kds.id == kds_order.id:
                        batch_number = idx
                        break
            
            orders.append({
                'id': kds_order.id,
                'name': kds_order.name,
                'state': kds_order.state,
                'pos_order_id': kds_order.pos_order_id.id if kds_order.pos_order_id else False,
                'order_lines': order_lines,
                'partner_name': kds_order.pos_order_id.partner_id.name if kds_order.pos_order_id and kds_order.pos_order_id.partner_id else 'Guest',
                'selected_items': selected_items,
                'table_name': table_name,
                'order_number': order_number,
                'guest_count': guest_count,
                'created_at': created_at,
                'order_type': order_type,  # dine_in, takeaway, or delivery
                'preset_name': preset_name,  # Original preset name for reference
                'batch_number': batch_number,  # Which batch this is (1, 2, 3, etc.)
            })
        
        return {'success': True, 'orders': orders}
    
    @http.route('/kds/change_state', type='json', auth='public')
    def kds_change_state(self, order_id, new_state):
        """Change state of a single KDS order"""
        try:
            order = request.env['kds.order'].sudo().browse(order_id)
            if order.exists():
                # Clear selected items when state changes
                order.write({
                    'state': new_state,
                    'selected_items': '[]'  # Reset selections on state change
                })
                request.env.cr.commit()  # Explicit commit
                return {
                    'success': True, 
                    'order_id': order_id,
                    'new_state': new_state,
                    'message': 'State changed successfully'
                }
            else:
                return {
                    'success': False,
                    'error': 'Order not found'
                }
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    @http.route('/kds/batch_change', type='json', auth='public')
    def kds_batch_change(self, kds_ids, new_state):
        """Batch change state for multiple KDS orders"""
        recs = request.env['kds.order'].sudo().browse(kds_ids)
        recs.write({'state': new_state})
        return {'success': True}
    
    @http.route('/kds/check_updates', type='json', auth='public')
    def kds_check_updates(self, last_update=None):
        """Lightweight check if there are any updates - returns only True/False"""
        try:
            # Get the most recent write_date from active orders
            kds_orders = request.env['kds.order'].sudo().search(
                [('state', '!=', 'served')], 
                limit=1, 
                order='write_date desc'
            )
            
            if not kds_orders:
                # Check if we previously had orders (meaning they might have been served)
                if last_update:
                    return {
                        'has_updates': True,  # Refresh to show empty state
                        'last_update': None
                    }
                return {
                    'has_updates': False,
                    'last_update': last_update
                }
            
            latest_write = kds_orders[0].write_date.isoformat() if kds_orders[0].write_date else None
            
            # First time - need to load
            if not last_update:
                return {
                    'has_updates': True,
                    'last_update': latest_write
                }
            
            # Check if anything changed
            has_updates = latest_write != last_update if latest_write else False
            
            return {
                'has_updates': has_updates,
                'last_update': latest_write
            }
        except Exception as e:
            return {
                'has_updates': False,
                'last_update': last_update,
                'error': str(e)
            }
    
    @http.route('/kds/toggle_item', type='json', auth='public')
    def kds_toggle_item(self, order_id, item_id, selected):
        """Toggle item selection status"""
        try:
            order = request.env['kds.order'].sudo().browse(order_id)
            if not order.exists():
                return {'success': False, 'error': 'Order not found'}
            
            # Parse current selected items
            try:
                selected_items = json.loads(order.selected_items or '[]')
            except:
                selected_items = []
            
            # Toggle selection
            item_id_str = str(item_id)
            if selected:
                # Add to selected if not already there
                if item_id_str not in selected_items:
                    selected_items.append(item_id_str)
            else:
                # Remove from selected
                if item_id_str in selected_items:
                    selected_items.remove(item_id_str)
            
            # Save back to order (this will trigger bus notification via write method)
            order.write({'selected_items': json.dumps(selected_items)})
            request.env.cr.commit()
            
            # Get total items count - use line_ids if available, otherwise fall back to pos_order lines
            if order.line_ids:
                total_items = len(order.line_ids)
            elif order.pos_order_id:
                total_items = len(order.pos_order_id.lines)
            else:
                total_items = 1
            selected_count = len(selected_items)
            
            # Check if all items are selected (but don't auto-advance yet)
            auto_advanced = False
            new_state = None
            all_selected = selected_count == total_items and total_items > 0
            
            if all_selected:
                # Determine next state but let frontend trigger the actual move
                if order.state == 'ordered':
                    new_state = 'cooking'
                elif order.state == 'cooking':
                    new_state = 'completed'
                elif order.state == 'completed':
                    new_state = 'served'
                
                # Mark that all items are selected
                auto_advanced = True
            
            return {
                'success': True,
                'selected_items': selected_items,
                'selected_count': selected_count,
                'total_items': total_items,
                'auto_advanced': auto_advanced,
                'new_state': new_state
            }
            
        except Exception as e:
            return {'success': False, 'error': str(e)}