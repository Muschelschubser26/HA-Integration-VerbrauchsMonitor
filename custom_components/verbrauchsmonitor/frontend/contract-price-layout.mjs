/** Remove HA's standard form-row gap only within the contract price wizard. */
const priceFields = new Map([
  ["base_price_includes_vat", "next_base_price_input"],
  ["purchase_price_includes_vat", "next_purchase_price_input"],
  ["feed_in_price_includes_vat", "feed_in_price_input"],
  ["monthly_advance_includes_vat", "monthly_advance_input"],
]);

export function compactContractPriceCheckbox(node) {
  const field = node.localName === "ha-checkbox" ? node.getRootNode().host : node;
  const price = priceFields.get(field?.schema?.name);
  if (!price) return;
  const form = field.getRootNode().host;
  const schema = form?.schema;
  if (form?.localName !== "ha-form" || !Array.isArray(schema) ||
      !schema.some(item => item.name === "primary_billing_type") ||
      !schema.some(item => item.name === "monthly_advance_input")) return;

  const input = field.previousElementSibling;
  if (input?.schema?.name !== price) return;
  input.style.marginBottom = "0";
  // Preserve a touch-friendly target while aligning the checkbox to the top.
  const checkbox = field.shadowRoot?.querySelector("ha-checkbox");
  if (checkbox) {
    checkbox.style.minHeight = "44px";
    checkbox.style.justifyContent = "flex-start";
  }
}
