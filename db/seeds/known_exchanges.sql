-- db/seeds/known_exchanges.sql
-- Seed CEX wallets (add more from Dune labels.addresses)

INSERT INTO entities (name, entity_type, is_confirmed, confidence) VALUES
('Binance',   'exchange', TRUE, 0.99),
('Coinbase',  'exchange', TRUE, 0.99),
('OKX',       'exchange', TRUE, 0.99),
('Bybit',     'exchange', TRUE, 0.99),
('Kraken',    'exchange', TRUE, 0.99),
('Bitfinex',  'exchange', TRUE, 0.99),
('KuCoin',    'exchange', TRUE, 0.99),
('Gemini',    'exchange', TRUE, 0.99)
ON CONFLICT DO NOTHING;

-- Seed known DEX contracts (Ethereum mainnet)
INSERT INTO dex_contracts (address, name, protocol, version) VALUES
('0x7a250d5630b4cf539739df2c5dacb4c659f2488d', 'Uniswap V2 Router',      'uniswap',    'v2'),
('0xe592427a0aece92de3edee1f18e0157c05861564', 'Uniswap V3 Router',      'uniswap',    'v3'),
('0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45', 'Uniswap Universal Router','uniswap',   'universal'),
('0xd9e1ce17f2641f24ae83637ab66a2cca9c378b9f', 'SushiSwap Router',       'sushiswap',  'v1'),
('0x1111111254eeb25477b68fb85ed929f73a960582', '1inch V5 Aggregator',    '1inch',      'v5'),
('0x111111125421ca6dc452d289314280a0f8842a65', '1inch V6 Aggregator',    '1inch',      'v6'),
('0xdef1c0ded9bec7f1a1670819833240f027b25eff', '0x Exchange Proxy',       '0x',         'v4'),
('0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad', 'Uniswap Universal Router 2', 'uniswap', 'universal2'),
('0x6131b5fae19ea4f9d964eac0408e4408b66337b5', 'KyberSwap',              'kyber',      'v3'),
('0xe66b31678d6c16e9ebf358268a790b763c133750', 'Paraswap',               'paraswap',   'v5')
ON CONFLICT DO NOTHING;
