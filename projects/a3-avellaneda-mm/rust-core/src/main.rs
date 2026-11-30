fn main() {
    let mut ob = a3_mm_core::OrderBook::new(10000, 10001, 500);
    let id = ob.place_order(a3_mm_core::Side::Sell, 10001, 10, 0, 2).unwrap();
    println!("placed order {}", id);
    println!("fills: {}", ob.match_market_order(a3_mm_core::Side::Buy, 4, 1, 2));
}