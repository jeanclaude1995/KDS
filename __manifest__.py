{
    'name': 'Kitchen Display System',
    'version': '1.0',
    'category': 'Point of Sale',
    'summary': 'Display POS Orders for the kitchen staff',
    'description': """
        Kitchen Display System for Odoo POS
        ===================================
        
        This module provides a kitchen display system that automatically shows
        orders from the Point of Sale system to kitchen staff.
        
        Features:
        - Automatic order movement from POS to kitchen display
        - Real-time order status updates
        - Order workflow management (To cook → Ready → Completed)
        - Priority calculation based on order amount
        - Guest count and order type tracking
    """,
    'author': 'Jean Claude',
    'depends': ['point_of_sale', 'website', 'bus'],
    'data': [
        'views/kds_template.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'kitchen_display/static/src/js/kds_bus.js',
        ],
        'point_of_sale.assets': [
            'kitchen_display/static/src/js/pos_orderline_fix.js',
        ],
    },
    'images': [
        'static/src/img/kds_logo.png',
    ],
    'icon': 'static/src/img/kds_logo.png',
    'installable': True,
    'application': True,
    'auto_install': False,
}