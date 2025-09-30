/** @odoo-module ** */

import { Orderline } from '@point_of_sale/app/components/orderline/orderline';
import { Order } from '@point_of_sale/app/components/order/order';
import { patch } from '@web/core/utils/patch';

// Helper function to safely parse notes
function safeParseNotes(noteValue) {
    try {
        const note = noteValue || "[]";
        
        // First try to parse as JSON
        const parsed = JSON.parse(note);
        
        // If it's not an array, wrap it in an array
        if (!Array.isArray(parsed)) {
            return [parsed];
        }
        
        return parsed;
    } catch (error) {
        // If JSON parsing fails, treat as plain text
        console.warn('Note is not valid JSON, treating as plain text:', noteValue);
        
        const note = noteValue || "";
        
        // If empty, return empty array
        if (!note.trim()) {
            return [];
        }
        
        // Split by pipe separator if it exists (common format)
        if (note.includes('|')) {
            return note.split('|').map(n => n.trim()).filter(n => n);
        }
        
        // Otherwise, return as single item in array
        return [note.trim()];
    }
}

// Patch the Orderline component to fix JSON parsing error in getInternalNotes
patch(Orderline.prototype, {
    /**
     * Override getInternalNotes to handle both JSON and plain text formats
     * This fixes the error when note field contains plain text like "✅ Complete"
     * instead of valid JSON
     */
    getInternalNotes() {
        return safeParseNotes(this.line.note);
    }
});

// Patch the Order component to fix JSON parsing error in getInternalNotes
patch(Order.prototype, {
    /**
     * Override getInternalNotes to handle both JSON and plain text formats
     * This fixes the error when internal_note field contains plain text
     * instead of valid JSON
     */
    getInternalNotes() {
        return safeParseNotes(this.props.order.internal_note);
    }
});
