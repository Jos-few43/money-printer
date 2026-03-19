from arbitrage.pair_mapping import normalize_dex_pair, DEX_PAIR_MAP


class TestPairMapping:
    def test_normalize_wbtc_usdc_to_btc_usdt(self):
        assert normalize_dex_pair("WBTC/USDC") == "BTC/USDT"

    def test_normalize_weth_usdc_to_eth_usdt(self):
        assert normalize_dex_pair("WETH/USDC") == "ETH/USDT"

    def test_normalize_weth_usdt_to_eth_usdt(self):
        assert normalize_dex_pair("WETH/USDT") == "ETH/USDT"

    def test_normalize_sol_usdc_to_sol_usdt(self):
        assert normalize_dex_pair("SOL/USDC") == "SOL/USDT"

    def test_passthrough_for_standard_pair(self):
        assert normalize_dex_pair("BTC/USDT") == "BTC/USDT"

    def test_dex_pair_map_has_jupiter_entries(self):
        assert "jupiter_sol" in DEX_PAIR_MAP
        assert "BTC/USDT" in DEX_PAIR_MAP["jupiter_sol"]

    def test_dex_pair_map_has_uniswap_eth_entries(self):
        assert "uniswap_eth" in DEX_PAIR_MAP
        assert "ETH/USDT" in DEX_PAIR_MAP["uniswap_eth"]

    def test_dex_pair_map_has_uniswap_base_entries(self):
        assert "uniswap_base" in DEX_PAIR_MAP
        assert "ETH/USDT" in DEX_PAIR_MAP["uniswap_base"]
