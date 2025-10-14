{
    'name': 'Kitchen Display System (KDS)',
    'version': '1.0.0',
    'category': 'Point of Sale',
    # 'summary': 'KDS that integrates with POS orders: ordered -> cooking -> completed -> served',
    'description': """
    Kitchen Display System for Odoo 18.
    Creates kds.order records linked to pos.order and provides a KDS UI
    with automatic updates when orders are created or modified from POS.
    """,
    'author': 'jean claude',
    'website': '',
    'license': 'LGPL-3',
    'depends': ['base', 'point_of_sale', 'web'],
    'data': [
        'security/kds_security.xml',
        'security/ir.model.access.csv',
        'views/kds_page.xml',
        'views/kds_menu.xml',
        'views/kds_view.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}