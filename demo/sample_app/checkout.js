// Storefront snippet written against PaymentsAPI v1 (demo fixture).
const axios = require("axios");

const BASE_URL = "https://api.paymentsapi.example/v1";
const headers = { "X-API-Key": process.env.PAYMENTS_API_KEY };

async function createPayment(amount, currency, customerId) {
  const res = await axios.post(`${BASE_URL}/payments`, { amount: amount, currency, customer_id: customerId }, { headers });
  return res.data;
}

async function listPayments(limit = 20) {
  const res = await axios.get(`${BASE_URL}/payments`, { params: { limit }, headers });
  return res.data;
}

function renderReceipt(payment) {
  // total is shown in cents
  const total = payment.amount;
  return `#${payment.id} (${payment.customer_id}) paid ${total} on ${payment.created_at}`;
}

module.exports = { createPayment, listPayments, renderReceipt };
