from odoo import http, fields
from datetime import timedelta, datetime
from odoo.http import request
import json
import pytz

class KitchenDisplayController(http.Controller):
    # Cache to store frozen completion times
    _frozen_times = {}
    
    def get_local_time(self):
        """Get current local time in HH:MM format"""
        try:
            # Get current UTC time
            utc_now = fields.Datetime.now()
            # Convert to local time (assuming server is in local timezone)
            local_time = utc_now.strftime('%H:%M')
            print(f"🔍 DEBUG: UTC time: {utc_now}, Local time: {local_time}")
            return local_time
        except Exception as e:
            print(f"🔍 DEBUG: Error getting local time: {e}")
            # Fallback to simple datetime
            fallback_time = datetime.now().strftime('%H:%M')
            print(f"🔍 DEBUG: Fallback time: {fallback_time}")
            return fallback_time
    def _normalize_notes(self, existing):
        try:
            parsed = json.loads(existing or '')
            if not isinstance(parsed, list):
                parsed = str(existing) if str(existing).strip() else ''
        except Exception:
            parsed = [n.strip() for n in str(existing or '').split('|') if n.strip()]
        normalized = ''
        for n in parsed:
            if isinstance(n, dict) and 'name' in n:
                normalized.append(n)
            # elif isinstance(n, str):
            #     normalized.append({'name': n, 'type': 'kds'})
            # else:
            #     normalized.append({'name': str(n), 'type': 'kds'})
        return normalized

    def _strip_kds_markers(self, existing):
        prefixes = ['✅ Completed at', '✅ Ready Completed at', '🍽️ SERVED at']
        tags = self._normalize_notes(existing)
        cleaned = [t for t in tags if not any(t.get('name', '').strip().startswith(p) for p in prefixes)]
        return json.dumps(cleaned, ensure_ascii=False)

    def _clean_display_notes(self, existing):
        """Extract and return only the timestamp from KDS control markers, or an empty string.

        - If notes are a JSON array, extract the latest timestamp from KDS markers.
        - If plain string, extract the latest timestamp from KDS phrases.
        """
        if not existing:
            return ''

        timestamp = None
        prefixes = {
            '✅ Completed at ': 'completed',
            '✅ Ready Completed at ': 'ready_completed',
            '🍽️ SERVED at ': 'served'
        }

        # Try parsing as JSON first
        try:
            parsed = json.loads(existing)
            if isinstance(parsed, list):
                # Search for the latest timestamp, prioritizing 'Ready Completed' then 'Completed'
                latest_timestamp = None
                for t in reversed(parsed): # Iterate in reverse to get the latest
                    name = ''
                    if isinstance(t, dict):
                        name = t.get('name', '')
                    elif isinstance(t, str):
                        name = t
                    name = str(name).strip()

                    for prefix, _type in prefixes.items():
                        if name.startswith(prefix):
                            current_ts = name.replace(prefix, '').strip()
                            if current_ts:
                                # Ensure no milliseconds in extracted time
                                if '.' in current_ts:
                                    current_ts = current_ts.split('.')[0]
                                # Prioritize 'Ready Completed' over 'Completed' if both exist
                                if _type == 'ready_completed':
                                    return current_ts # Found highest priority, return immediately
                                elif _type == 'completed' and not latest_timestamp:
                                    latest_timestamp = current_ts # Keep searching for ready_completed
                                elif _type == 'served' and not latest_timestamp:
                                    latest_timestamp = current_ts # Keep searching for ready_completed or completed
                if latest_timestamp:
                    return latest_timestamp
        except Exception:
            pass # Fallback to plain string parsing

        # Plain string path: extract timestamp using regex
        import re
        # Regex to find any of the prefixes followed by a timestamp
        # It captures the timestamp part
        # Prioritize 'Ready Completed' then 'Completed' then 'Served'
        patterns = [
            r'✅ Ready Completed at\s*([^|\n]+)',
            r'✅ Completed at\s*([^|\n]+)',
            r'🍽️ SERVED at\s*([^|\n]+)'
        ]

        for pattern in patterns:
            time_match = re.search(pattern, existing)
            if time_match:
                timestamp = time_match.group(1).strip()
                if '.' in timestamp:
                    timestamp = timestamp.split('.')[0]
                return timestamp # Return the first (highest priority) match

        return '' # No timestamp found
    
    @http.route('/kds', type='http', auth='public', website=True)
    def kitchen_display_page(self, **kwargs):
        """Kitchen Display Page"""
        return request.render('kitchen_display.kds_template')
    
    @http.route('/kds/api/orders', type='json', auth='public')
    def get_orders_api(self, **kwargs):
        """Get orders for kitchen display"""
        def safe_response(data=None, success=True, error=None):
            if data is None:
                data = {'paid': [], 'ready': [], 'completed': []}
            response = {
                'success': success,
                'data': data,
                'counts': {
                    'paid': len(data.get('paid', [])),
                    'ready': len(data.get('ready', [])),
                    'completed': len(data.get('completed', []))
                },
                'meta': {
                    'debug': 'safe_response_wrapper',
                    'timestamp': fields.Datetime.now().isoformat()
                }
            }
            if error:
                response['error'] = str(error)
                response['meta']['error_details'] = str(error)
            return response

        try:
            print("🔍 DEBUG: get_orders_api called")

            cutoff = fields.Datetime.now() - timedelta(hours=12)
            domain = [('date_order', '>=', cutoff)]

            # Use admin user for accessing orders
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            if admin_user:
                orders = request.env['pos.order'].sudo().with_user(admin_user).search(domain, order='date_order desc')
            else:
                orders = request.env['pos.order'].sudo().search(domain, order='date_order desc')

            print(f"🔍 DEBUG: Found {len(orders)} orders in last 12 hours")

            orders_by_state = {
                'paid': [],
                'ready': [],
                'completed': []
            }

            # Iterate all orders; do not collapse different orders by pos_reference/name.
            # Frontend will also dedupe safely by unique id when needed.
            for order in orders:

                order_data = self.format_order(order)
                all_lines = order.lines
                completed_lines = all_lines.filtered(lambda l: '✅ Completed' in (l.note or ''))
                ready_completed_lines = all_lines.filtered(lambda l: '✅ Ready Completed' in (l.note or ''))
                served_lines = all_lines.filtered(lambda l: '🍽️ SERVED' in (l.note or ''))

                if len(served_lines) > 0:
                    print(f"🔍 DEBUG: Order {order.name} served - skipping")
                    continue

                # Determine bucket - prioritize completion status over POS state
                if len(ready_completed_lines) == len(all_lines) and len(all_lines) > 0:
                    state = 'completed'
                    print(f"🔍 DEBUG: Order {order.name} -> COMPLETED")
                elif len(completed_lines) == len(all_lines) and len(all_lines) > 0:
                    state = 'ready'
                    print(f"🔍 DEBUG: Order {order.name} -> READY")
                else:
                    # For new/draft orders or partially progressed ones, show in Ordered
                    state = 'paid'
                    print(f"🔍 DEBUG: Order {order.name} (POS state: {order.state}) -> PAID (Ordered section)")

                orders_by_state[state].append(order_data)

            # Deduplicate within each bucket
            def _dedupe_list(records):
                by_key = {}
                for rec in records:
                    # Deduplicate strictly by unique order id to avoid collapsing multiple orders
                    # that may share the same pos_reference or display name.
                    key = rec.get('id')
                    prev = by_key.get(key)
                    if not prev:
                        by_key[key] = rec
                    else:
                        prev_date = prev.get('order_date') or ''
                        cur_date = rec.get('order_date') or ''
                        if cur_date > prev_date:
                            by_key[key] = rec
                return list(by_key.values())

            for key in list(orders_by_state.keys()):
                orders_by_state[key] = _dedupe_list(orders_by_state[key])

            response_data = {
                'paid': orders_by_state.get('paid', []),
                'ready': orders_by_state.get('ready', []),
                'completed': orders_by_state.get('completed', [])
            }

            safe_resp = safe_response(data=response_data, success=True)
            safe_resp['meta'].update({
                'debug': 'deduped_by_id_only',
                'paid': [{'id': o.get('id'), 'name': o.get('name'), 'pos_reference': o.get('pos_reference'), 'order_date': o.get('order_date')} for o in orders_by_state.get('paid', [])],
                'ready': [{'id': o.get('id'), 'name': o.get('name'), 'pos_reference': o.get('pos_reference'), 'order_date': o.get('order_date')} for o in orders_by_state.get('ready', [])],
                'completed': [{'id': o.get('id'), 'name': o.get('name'), 'pos_reference': o.get('pos_reference'), 'order_date': o.get('order_date')} for o in orders_by_state.get('completed', [])],
            })

            # Safe debug print of counts (no 'ordered' key in response)
            print(
                "🔍 DEBUG: Returning response counts -> "
                f"paid={len(response_data.get('paid', []))}, "
                f"ready={len(response_data.get('ready', []))}, "
                f"completed={len(response_data.get('completed', []))}"
            )
            return safe_resp

        except Exception as e:
            print(f"❌ DEBUG: Exception in get_orders_api: {e}")
            import traceback
            print(traceback.format_exc())
            error_response = safe_response(success=False, error=e)
            error_response['meta']['debug'] = 'error_occurred'
            return error_response


    @http.route('/kds/api/orders/<int:order_id>/items/<int:line_id>/complete', type='json', auth='public')
    def complete_food_item(self, order_id, line_id, **kwargs):
        """Mark a specific food item as completed"""
        try:
            # Validate parameters
            if not order_id or order_id <= 0:
                print(f"❌ DEBUG: Invalid order_id: {order_id}")
                return {
                    'success': False,
                    'error': f'Invalid order ID: {order_id}'
                }
            
            if not line_id or line_id <= 0:
                print(f"❌ DEBUG: Invalid line_id: {line_id}")
                return {
                    'success': False,
                    'error': f'Invalid line ID: {line_id}'
                }
            
            # Debug logging
            print(f"🔍 DEBUG: Completing item {line_id} for order {order_id}")
            
            # Use admin user context for accessing POS orders
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            if admin_user:
                order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)
                line = request.env['pos.order.line'].sudo().with_user(admin_user).browse(line_id)
            else:
                # Fallback to system user
                order = request.env['pos.order'].sudo().browse(order_id)
                line = request.env['pos.order.line'].sudo().browse(line_id)
            
            print(f"🔍 DEBUG: Order found: {order.name}, State: {order.state}")
            print(f"🔍 DEBUG: Line found: {line.product_id.name if line.product_id else 'Unknown'}")
            
            # Verify the line belongs to this order
            if line.order_id.id != order_id:
                print(f"❌ DEBUG: Line {line_id} does not belong to order {order_id}")
                return {
                    'success': False,
                    'error': 'Line does not belong to this order'
                }
            
            # Check if we're in ready tab (from frontend)
            # Try multiple ways to get the from_ready_tab parameter
            is_ready_tab = False
            
            # Method 1: Try kwargs first
            if 'from_ready_tab' in kwargs:
                is_ready_tab = kwargs['from_ready_tab']
                print(f"🔍 DEBUG: Got from_ready_tab from kwargs: {is_ready_tab}")
            
            # Method 2: Try request.jsonrequest
            elif hasattr(request, 'jsonrequest') and request.jsonrequest:
                is_ready_tab = request.jsonrequest.get('from_ready_tab', False)
                print(f"🔍 DEBUG: Got from_ready_tab from request.jsonrequest: {is_ready_tab}")
            
            # Method 3: Try parsing request body directly
            else:
                try:
                    import json
                    request_body = request.httprequest.get_data(as_text=True)
                    print(f"🔍 DEBUG: Raw request body: {request_body}")
                    if request_body:
                        parsed_body = json.loads(request_body)
                        is_ready_tab = parsed_body.get('from_ready_tab', False)
                        print(f"🔍 DEBUG: Got from_ready_tab from parsed body: {is_ready_tab}")
                except Exception as e:
                    print(f"🔍 DEBUG: Error parsing request body: {e}")
            
            # Method 4: Check if the item is already completed but not ready-completed
            # This indicates we're likely in the Ready tab
            if not is_ready_tab and '✅ Completed' in (line.note or '') and '✅ Ready Completed' not in (line.note or ''):
                print(f"🔍 DEBUG: Item is completed but not ready-completed, assuming Ready tab context")
                is_ready_tab = True
            
            print(f"🔍 DEBUG: Final is_ready_tab: {is_ready_tab}")
            print(f"🔍 DEBUG: line.note: '{line.note}'")
            
            # Check if item is already completed based on context
            if is_ready_tab:
                # In ready tab, check if already ready completed
                print(f"🔍 DEBUG: Checking ready tab completion - has '✅ Ready Completed': {'✅ Ready Completed' in (line.note or '')}")
                if '✅ Ready Completed' in (line.note or ''):
                    print(f"⚠️ DEBUG: Item {line_id} is already ready completed")
                    return {
                        'success': False,
                        'error': 'Item is already ready completed'
                    }
                # Note: Items with '✅ Completed' status are allowed to be clicked in ready tab
                # to mark them as '✅ Ready Completed'
                print(f"✅ DEBUG: Item {line_id} can be marked as ready completed (has '✅ Completed': {'✅ Completed' in (line.note or '')})")
            else:
                # In to_cook tab, check if already completed
                print(f"🔍 DEBUG: Checking to_cook tab completion - has '✅ Completed': {'✅ Completed' in (line.note or '')}")
                if '✅ Completed' in (line.note or ''):
                    print(f"⚠️ DEBUG: Item {line_id} is already completed")
                    return {
                        'success': False,
                        'error': 'Item is already completed'
                    }
                print(f"✅ DEBUG: Item {line_id} can be marked as completed")
            
            # Mark the line as completed based on context (store as JSON array string for POS compatibility)
            new_note = ''
            if is_ready_tab:
                # Mark as ready completed
                completion_note = f"✅ Ready Completed at {fields.Datetime.now()}"
                new_note = f"{line.note} | {completion_note}" if line.note else completion_note
                print(f"✅ DEBUG: Item {line_id} marked as ready completed")
            else:
                # Mark as completed
                completion_note = f"✅ Completed at {fields.Datetime.now()}"
                new_note = f"{line.note} | {completion_note}" if line.note else completion_note
                print(f"✅ DEBUG: Item {line_id} marked as completed")
            
            line.write({'note': new_note})
            
            # Update KDS timestamps when order state changes
            if hasattr(order, 'update_kds_timestamps'):
                order.update_kds_timestamps()
            
            # Check completion counts after the current update
            all_lines = order.lines
            completed_lines = all_lines.filtered(lambda l: '✅ Completed' in (l.note or ''))
            ready_completed_lines = all_lines.filtered(lambda l: '✅ Ready Completed' in (l.note or ''))

            completed_count = len(completed_lines)
            ready_completed_count = len(ready_completed_lines)
            total_count = len(all_lines)

            print(f"🔍 DEBUG: Total lines: {total_count}, Completed lines: {completed_count}, Ready Completed lines: {ready_completed_count}")

            # Determine order status based on current counts (no +1)
            if is_ready_tab:
                order_status = 'completed' if (ready_completed_count == total_count and total_count > 0) else 'ready'
            else:
                order_status = 'ready' if (completed_count == total_count and total_count > 0) else 'paid'

            # Build completion statistics (no +1)
            if is_ready_tab:
                completion_stats = {
                    'completed_count': ready_completed_count,
                    'total_count': total_count,
                    'completion_percentage': round((ready_completed_count / total_count) * 100, 1) if total_count else 0,
                    'all_completed': ready_completed_count == total_count and total_count > 0,
                }
            else:
                completion_stats = {
                    'completed_count': completed_count,
                    'total_count': total_count,
                    'completion_percentage': round((completed_count / total_count) * 100, 1) if total_count else 0,
                    'all_completed': completed_count == total_count and total_count > 0,
                }
            
            print(f"📊 DEBUG: Completion stats: {completion_stats}")
            print(f"📊 DEBUG: Final order status: {order_status}")
            
            # Update order status in database if all items are completed
            if completion_stats['all_completed']:
                print(f"🎉 DEBUG: All items completed for current stage! Updating order status in database")
            
            return {
                'success': True,
                'message': f'Food item "{line.product_id.name}" marked as completed',
                'all_completed': completion_stats['all_completed'],
                'completed_count': completion_stats['completed_count'],
                'total_count': completion_stats['total_count'],
                'completion_percentage': completion_stats['completion_percentage'],
                'order_status': order_status,
                'remaining_items': completion_stats['total_count'] - completion_stats['completed_count'],
                'debug_info': {
                    'order_id': order_id,
                    'line_id': line_id,
                    'order_name': order.name,
                    'order_state': order.state,
                    'total_lines': len(all_lines),
                    'completed_lines': len(completed_lines)
                }
            }
            
        except Exception as e:
            print(f"❌ DEBUG: Exception in complete_food_item: {e}")
            return {
                'success': False,
                'error': str(e)
            }
    

    @http.route('/kds/api/orders/<int:order_id>/start-cooking', type='json', auth='public')
    def start_cooking(self, order_id, **kwargs):
        """Mark all food items in an order as completed to start cooking."""
        try:
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)

            for line in order.lines:
                if '✅ Completed' not in (line.note or ''):
                    completion_note = f"✅ Completed at {fields.Datetime.now()}"
                    new_note = f"{line.note} | {completion_note}" if line.note else completion_note
                    line.write({'note': new_note})

            # Update KDS timestamps when order state changes
            if hasattr(order, 'update_kds_timestamps'):
                order.update_kds_timestamps()

            return {'success': True, 'message': 'Order started cooking successfully'}
        except Exception as e:
            return {'success': False, 'error': str(e)}

    @http.route('/kds/api/orders/<int:order_id>/mark-done', type='json', auth='public')
    def mark_order_done(self, order_id, **kwargs):
        """Mark all food items in an order as completed."""
        try:
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)

            for line in order.lines:
                if '✅ Ready Completed' not in (line.note or ''):
                    completion_note = f"✅ Ready Completed at {fields.Datetime.now()}"
                    new_note = f"{line.note} | {completion_note}" if line.note else completion_note
                    line.write({'note': new_note})

            # Update KDS timestamps when order state changes
            if hasattr(order, 'update_kds_timestamps'):
                order.update_kds_timestamps()

            return {'success': True, 'message': 'Order marked as done successfully'}
        except Exception as e:
            return {'success': False, 'error': str(e)}
    

    @http.route('/kds/api/orders/<int:order_id>/reset', type='json', auth='public')
    def reset_order(self, order_id, **kwargs):
        """Reset all kitchen workflow states for items in an order and move back to Ordered section"""
        try:
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)

            print(f"🔍 DEBUG: Resetting kitchen workflow for order {order.id} (POS state: {order.state})")
            
            # Reset the frozen time cache for this order
            if order_id in self._frozen_times:
                del self._frozen_times[order_id]
                print(f"🔍 DEBUG: Reset frozen time for order {order_id}")
            
            # Reset kitchen workflow notes - clear all completion markers
            # This moves the order back to "Ordered" section
            for line in order.lines:
                original_note = line.note or ''
                new_note = self._strip_kds_markers(original_note)
                line.write({'note': new_note})
                print(f"🔍 DEBUG: Reset line {line.id} ({line.product_id.name}) notes list -> {new_note}")
            
            # Update the order's date_order to current time so it shows current time in Ordered section
            current_time = fields.Datetime.now()
            order.write({'date_order': current_time})
            print(f"🔍 DEBUG: Updated order {order.id} date_order to current time: {current_time} (local: {self.get_local_time()})")
            
            print(f"✅ DEBUG: Kitchen workflow reset for order {order.id}, moved back to Ordered section with current time")

            return {
                'success': True,
                'message': f'Order reset successfully - moved back to Ordered section with current time'
            }
        except Exception as e:
            print(f"❌ DEBUG: Error in reset_order: {e}")
            return {'success': False, 'error': str(e)}

    def get_order_display_time(self, order):
        """Get display time for an order based on current state"""
        # Determine current order state
        all_lines = order.lines
        completed_lines = all_lines.filtered(lambda l: '✅ Completed' in (l.note or ''))
        ready_completed_lines = all_lines.filtered(lambda l: '✅ Ready Completed' in (l.note or ''))
        
        print(f"🔍 DEBUG: Order {order.id} - Total: {len(all_lines)}, Completed: {len(completed_lines)}, Ready Completed: {len(ready_completed_lines)}")
        
        # Check if order is completed (all items ready completed)
        if len(ready_completed_lines) == len(all_lines) and len(all_lines) > 0:
            # Order is completed - show frozen time (set once, never update)
            if order.id not in self._frozen_times:
                # First time in completed section - freeze the current time
                self._frozen_times[order.id] = self.get_local_time()
                print(f"🔍 DEBUG: Order {order.id} - COMPLETED section (FREEZING time), time: {self._frozen_times[order.id]}")
            else:
                print(f"🔍 DEBUG: Order {order.id} - COMPLETED section (FROZEN), time: {self._frozen_times[order.id]}")
            return self._frozen_times[order.id]
        elif len(completed_lines) == len(all_lines) and len(all_lines) > 0:
            # Order is ready - show current time
            time_result = self.get_local_time()
            print(f"🔍 DEBUG: Order {order.id} - COOKING section, time: {time_result}")
            return time_result
        else:
            # Order is new - show order time
            if order.date_order:
                # Convert order date to local time
                time_result = order.date_order.strftime('%H:%M')
            else:
                time_result = '--:--'
            print(f"🔍 DEBUG: Order {order.id} - ORDERED section, time: {time_result}")
            return time_result
    
    
    def format_order(self, order):
        """Format order data for API response using pos.order model fields"""
        try:
            # Get table information
            # table_name = 'Walk-in'
            if hasattr(order, 'table_id') and order.table_id:
                table_name = order.table_id.name
            elif hasattr(order, 'table_stand_number') and order.table_stand_number:
                table_name = f"Table {order.table_stand_number}"
            elif order.partner_id:
                table_name = order.partner_id.name
            
            # Get order type (dine-in vs take-away)
            order_type = 'Dine In'
            if hasattr(order, 'take_away') and order.take_away:
                order_type = 'Take Away'
            
            # Get customer count
            # customer_count = 1
            # if hasattr(order, 'customer_count') and order.customer_count:
            customer_count = order.customer_count
            
            # Get tracking number or sequence number
            order_number = order.name
            if hasattr(order, 'tracking_number') and order.tracking_number:
                order_number = order.tracking_number
            elif hasattr(order, 'sequence_number') and order.sequence_number:
                order_number = f"#{order.sequence_number}"
            
            # Get server name
            server_name = 'Unknown'
            if order.user_id:
                server_name = order.user_id.name
            
            # Get food items from order lines (pos.order.line)
            food_items = []
            for line in order.lines:
                # Validate line has required data
                if not line or not line.id:
                    print(f"⚠️ DEBUG: Skipping invalid line in order {order.id}: {line}")
                    continue
                
                # Check if item is completed and extract completion time (from JSON markers)
                is_completed = '✅ Completed' in (line.note or '')
                completion_time = None
                if line.note:
                    try:
                        tags = json.loads(line.note)
                        if isinstance(tags, list):
                            # Prefer the latest Ready Completed, else Completed
                            for t in reversed(tags):
                                name = ''
                                if isinstance(t, dict):
                                    name = t.get('name', '')
                                elif isinstance(t, str):
                                    name = t
                                name = str(name)
                                if name.startswith('✅ Ready Completed at '):
                                    completion_time = name.replace('✅ Ready Completed at ', '').strip()
                                    break
                                if name.startswith('✅ Completed at '):
                                    completion_time = name.replace('✅ Completed at ', '').strip()
                                    # keep searching in case a Ready Completed exists later; do not break yet
                            if completion_time:
                                # Ensure no milliseconds in extracted time
                                if '.' in completion_time:
                                    completion_time = completion_time.split('.')[0]
                    except Exception:
                        # Fallback to regex on plain string
                        import re
                        time_match = re.search(r'(?:Ready Completed|Completed) at (.+?)(?:\s|$)', line.note)
                        if time_match:
                            completion_time = time_match.group(1)
                            if '.' in completion_time:
                                completion_time = completion_time.split('.')[0]
                
                # Ensure line_id is always set and valid
                line_id = line.id
                if not line_id or line_id <= 0:
                    print(f"❌ DEBUG: Invalid line_id for line in order {order.id}: {line_id}")
                    continue
                
                item = {
                    'product_name': line.product_id.name if line.product_id else 'Unknown Product',
                    'quantity': line.qty,
                    'notes': self._clean_display_notes(line.note) or '',
                    'price_unit': line.price_unit,
                    'price_subtotal': line.price_subtotal,
                    'product_id': line.product_id.id if line.product_id else None,
                    'line_id': line_id,  # Ensure line ID is always valid
                    'completed': is_completed,  # Track completion status
                    'completion_time': completion_time  # Add completion timestamp
                }
                
                # Debug logging for line_id
                print(f"🔍 DEBUG: Added item to order {order.id}: product='{item['product_name']}', line_id={item['line_id']}")
                food_items.append(item)
            
            # Determine status based on completion
            # Note: Orders in 'draft' state are now included in 'paid' tab (shows immediately when placed)
            all_lines = order.lines
            completed_lines = all_lines.filtered(lambda l: '✅ Completed' in (l.note or ''))
            ready_completed_lines = all_lines.filtered(lambda l: '✅ Ready Completed' in (l.note or ''))
            
            if len(ready_completed_lines) == len(all_lines) and len(all_lines) > 0:
                kitchen_state = 'completed'
            elif len(completed_lines) == len(all_lines) and len(all_lines) > 0:
                kitchen_state = 'ready'
            else:
                kitchen_state = 'paid'
            
            return {
                'id': order.id,
                'name':'',
                'order_date': order.date_order.isoformat() if order.date_order else None,
                'table': f"TABLE {order.table_id.table_number}" if order.table_id else None,
                'status': kitchen_state,
                'total_amount': order.amount_total,
                'items': food_items,
                'notes': '', # pos.order does not have a 'note' field, so provide empty string
                'server': server_name,
                'customer_count': order.customer_count,
                'order_type': order_type,
                'take_away': getattr(order, 'take_away', False),
                'display_time': self.get_order_display_time(order),
                'kds_ordered_time': order.kds_ordered_time.isoformat() if hasattr(order, 'kds_ordered_time') and order.kds_ordered_time else None,
                'kds_cooking_time': order.kds_cooking_time.isoformat() if hasattr(order, 'kds_cooking_time') and order.kds_cooking_time else None,
                'kds_completed_time': order.kds_completed_time.isoformat() if hasattr(order, 'kds_completed_time') and order.kds_completed_time else None
            }
        except Exception as e:
            # Fallback if any field is missing
            return {
                'id': order.id,
                'name':'',
                'order_date': order.date_order.isoformat() if order.date_order else None,
                'table': f"TABLE {order.table_id.table_number}" if order.table_id else None,
                'status': 'paid' if order.state in ['paid', 'done'] else 'pending',
                'total_amount': order.amount_total,
                'items': [{
                    'product_name': line.product_id.name if line.product_id else 'Unknown Product',
                    'quantity': line.qty,
                    'notes': line.note or '',
                    'line_id': line.id
                } for line in order.lines],
                'notes': '', # pos.order does not have a 'note' field, so provide empty string
                'server': order.user_id.name if order.user_id else 'Unknown',
                'customer_count': order.customer_count,
                'order_type': 'Dine In',
                'take_away': False,
                'display_time': self.get_order_display_time(order),
                'kds_ordered_time': order.kds_ordered_time.isoformat() if hasattr(order, 'kds_ordered_time') and order.kds_ordered_time else None,
                'kds_cooking_time': order.kds_cooking_time.isoformat() if hasattr(order, 'kds_cooking_time') and order.kds_cooking_time else None,
                'kds_completed_time': order.kds_completed_time.isoformat() if hasattr(order, 'kds_completed_time') and order.kds_completed_time else None
            }
    
    @http.route('/kds/api/test', type='json', auth='public')
    def test_endpoint(self, **kwargs):
        """Test endpoint to debug parameter passing"""
        print(f"🔍 TEST DEBUG: kwargs: {kwargs}")
        print(f"🔍 TEST DEBUG: request.jsonrequest: {getattr(request, 'jsonrequest', None)}")
        return {
            'success': True,
            'kwargs': kwargs,
            'jsonrequest': getattr(request, 'jsonrequest', None)
        }

    @http.route('/kds/api/orders/<int:order_id>/status', type='json', auth='public')
    def update_order_status(self, order_id, **kwargs):
        """Update order status"""
        try:
            # Use admin user context for accessing POS orders
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            if admin_user:
                order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)
            else:
                # Fallback to system user
                order = request.env['pos.order'].sudo().browse(order_id)
            new_status = kwargs.get('status')
            
            # Since kitchen_state field doesn't exist, we can't update it
            # The status is determined by completion status of items
            return {
                'success': True,
                'message': f'Order {order.name} status is determined by item completion (kitchen_state field not available)'
            }
            
        except Exception as e:
            return {
                'success': False,
                'error': str(e)
            }
    
    @http.route('/kds/api/orders/<int:order_id>/mark-served', type='json', auth='public')
    def mark_order_served(self, order_id, **kwargs):
        """Mark order as served by adding a served marker to all order lines"""
        try:
            # Use admin user context for accessing POS orders
            admin_user = request.env['res.users'].sudo().search([('login', '=', 'admin')], limit=1)
            if admin_user:
                order = request.env['pos.order'].sudo().with_user(admin_user).browse(order_id)
            else:
                # Fallback to system user
                order = request.env['pos.order'].sudo().browse(order_id)
            
            print(f"🔍 DEBUG: Marking order {order.id} as served")
            
            # Mark all order lines as served by adding a special marker
            # served_timestamp = self._now_no_ms_str()
            for line in order.lines:
                served_note = f"🍽️ SERVED at {fields.Datetime.now()}"
                new_note = f"{line.note} | {served_note}" if line.note else served_note
                line.write({'note': new_note})
                print(f"🔍 DEBUG: Marked line {line.id} as served: {line.product_id.name}")
            
            # Do NOT change the POS order state or payment here
            # KDS should not alter POS transaction state. The served markers in notes
            # are sufficient for KDS to hide the order from the display.
            
            print(f"✅ DEBUG: Order {order.id} successfully marked as served")
            
            return {
                'success': True,
                'message': f'Order {order.name} marked as served and will be removed from display'
            }
            
        except Exception as e:
            print(f"❌ DEBUG: Error in mark_order_served: {e}")
            print(f"❌ DEBUG: Error type: {type(e)}")
            import traceback
            print(f"❌ DEBUG: Error traceback: {traceback.format_exc()}")
            return {
                'success': False,
                'error': str(e)
            }