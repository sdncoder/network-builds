| Link | A side | A address | B side | B address | Route km (IS-IS metric) |
|------|--------|-----------|--------|-----------|------|
| 1 | N1 Seattle eth1 | 10.1.1.0/31 | N2 San Francisco eth1 | 10.1.1.1/31 | 1,422 |
| 2 | N1 Seattle eth2 | 10.1.2.0/31 | N3 Los Angeles eth1 | 10.1.2.1/31 | 2,010 |
| 3 | N1 Seattle eth3 | 10.1.3.0/31 | N6 Salt Lake City eth1 | 10.1.3.1/31 | 1,464 |
| 4 | N1 Seattle eth4 | 10.1.4.0/31 | N7 Denver eth1 | 10.1.4.1/31 | 2,133 |
| 5 | N2 San Francisco eth2 | 10.1.5.0/31 | N3 Los Angeles eth2 | 10.1.5.1/31 | 727 |
| 6 | N2 San Francisco eth3 | 10.1.6.0/31 | N6 Salt Lake City eth2 | 10.1.6.1/31 | 1,254 |
| 7 | N3 Los Angeles eth3 | 10.1.7.0/31 | N5 Phoenix eth1 | 10.1.7.1/31 | 747 |
| 8 | N4 Chicago eth1 | 10.1.8.0/31 | N11 Minneapolis eth1 | 10.1.8.1/31 | 742 |
| 9 | N4 Chicago eth2 | 10.1.9.0/31 | N12 St. Louis eth1 | 10.1.9.1/31 | 549 |
| 10 | N4 Chicago eth3 | 10.1.10.0/31 | N13 Nashville eth1 | 10.1.10.1/31 | 832 |
| 11 | N4 Chicago eth4 | 10.1.11.0/31 | N15 Cleveland eth1 | 10.1.11.1/31 | 643 |
| 12 | N5 Phoenix eth2 | 10.1.12.0/31 | N8 Dallas eth1 | 10.1.12.1/31 | 1,850 |
| 13 | N5 Phoenix eth3 | 10.1.13.0/31 | N16 Albuquerque eth1 | 10.1.13.1/31 | 689 |
| 14 | N6 Salt Lake City eth3 | 10.1.14.0/31 | N7 Denver eth2 | 10.1.14.1/31 | 775 |
| 15 | N7 Denver eth3 | 10.1.15.0/31 | N10 Kansas City eth1 | 10.1.15.1/31 | 1,165 |
| 16 | N7 Denver eth4 | 10.1.16.0/31 | N16 Albuquerque eth2 | 10.1.16.1/31 | 700 |
| 17 | N8 Dallas eth2 | 10.1.17.0/31 | N9 Houston eth1 | 10.1.17.1/31 | 471 |
| 18 | N8 Dallas eth3 | 10.1.18.0/31 | N12 St. Louis eth2 | 10.1.18.1/31 | 1,146 |
| 19 | N8 Dallas eth4 | 10.1.19.0/31 | N16 Albuquerque eth3 | 10.1.19.1/31 | 1,227 |
| 20 | N9 Houston eth2 | 10.1.20.0/31 | N10 Kansas City eth2 | 10.1.20.1/31 | 1,353 |
| 21 | N9 Houston eth3 | 10.1.21.0/31 | N20 Miami eth1 | 10.1.21.1/31 | 2,024 |
| 22 | N10 Kansas City eth3 | 10.1.22.0/31 | N11 Minneapolis eth2 | 10.1.22.1/31 | 861 |
| 23 | N10 Kansas City eth4 | 10.1.23.0/31 | N16 Albuquerque eth4 | 10.1.23.1/31 | 1,507 |
| 24 | N11 Minneapolis eth3 | 10.1.24.0/31 | N19 Boston eth1 | 10.1.24.1/31 | 2,345 |
| 25 | N12 St. Louis eth3 | 10.1.25.0/31 | N13 Nashville eth2 | 10.1.25.1/31 | 531 |
| 26 | N13 Nashville eth3 | 10.1.26.0/31 | N14 Atlanta eth1 | 10.1.26.1/31 | 449 |
| 27 | N14 Atlanta eth2 | 10.1.27.0/31 | N17 Washington DC eth1 | 10.1.27.1/31 | 1,135 |
| 28 | N14 Atlanta eth3 | 10.1.28.0/31 | N20 Miami eth2 | 10.1.28.1/31 | 1,269 |
| 29 | N15 Cleveland eth2 | 10.1.29.0/31 | N17 Washington DC eth2 | 10.1.29.1/31 | 635 |
| 30 | N15 Cleveland eth3 | 10.1.30.0/31 | N19 Boston eth2 | 10.1.30.1/31 | 1,149 |
| 31 | N17 Washington DC eth3 | 10.1.31.0/31 | N18 New York eth1 | 10.1.31.1/31 | 425 |
| 32 | N17 Washington DC eth4 | 10.1.32.0/31 | N20 Miami eth3 | 10.1.32.1/31 | 1,939 |
| 33 | N18 New York eth2 | 10.1.33.0/31 | N19 Boston eth3 | 10.1.33.1/31 | 398 |
| 34 | N18 New York eth3 | 10.1.34.0/31 | N20 Miami eth4 | 10.1.34.1/31 | 2,285 |

| Host | Role | Address | Router port | Router address |
|------|------|---------|-------------|------|
| web4 | web server | 172.16.104.10/24 | N4 Chicago eth5 | 172.16.104.1/24 |
| web16 | web server | 172.16.116.10/24 | N16 Albuquerque eth5 | 172.16.116.1/24 |
| dns7 | DNS server | 172.16.107.10/24 | N7 Denver eth5 | 172.16.107.1/24 |
| dns17 | DNS server | 172.16.117.10/24 | N17 Washington DC eth5 | 172.16.117.1/24 |
| client2 | client | 172.16.102.10/24 | N2 San Francisco eth4 | 172.16.102.1/24 |
| client18 | client | 172.16.118.10/24 | N18 New York eth4 | 172.16.118.1/24 |

| Link | A side | A address | B side | B address | Use |
|------|--------|-----------|--------|-----------|-----|
| E1 | N2 San Francisco eth6 | 100.64.1.0/31 | isp1 eth1 | 100.64.1.1/31 | eBGP, AS 65000 to AS 64501 |
| E2 | N3 Los Angeles eth4 | 100.64.2.0/31 | isp1 eth2 | 100.64.2.1/31 | eBGP, AS 65000 to AS 64501 |
| E3 | N18 New York eth6 | 100.64.3.0/31 | isp2 eth1 | 100.64.3.1/31 | eBGP, AS 65000 to AS 64502 |
| E4 | N19 Boston eth4 | 100.64.4.0/31 | isp2 eth2 | 100.64.4.1/31 | eBGP, AS 65000 to AS 64502 |
| E5 | isp1 eth3 | 100.64.5.0/31 | isp2 eth3 | 100.64.5.1/31 | ISP peering, AS 64501 to AS 64502 |

| Host | Role | Address | Router port | Router address |
|------|------|---------|-------------|------|
| pop2 | anycast server | 172.16.122.10/24 and 198.51.100.1/32 | N2 San Francisco eth5 | 172.16.122.1/24 |
| pop18 | anycast server | 172.16.138.10/24 and 198.51.100.1/32 | N18 New York eth5 | 172.16.138.1/24 |
| user1 | internet user | 192.0.2.10/24 | isp1 eth4 | 192.0.2.1/24 |
| user2 | internet user | 203.0.113.10/24 | isp2 eth4 | 203.0.113.1/24 |
