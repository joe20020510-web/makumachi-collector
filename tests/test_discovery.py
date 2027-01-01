import unittest, datetime as dt
from zoneinfo import ZoneInfo
from discovery import eplus_list, corich_list, pia_detail, green_sessions, lawson_list
from collector import merge
NOW=dt.datetime(2027,1,1,10,tzinfo=ZoneInfo('Asia/Tokyo'))
class DiscoveryTests(unittest.TestCase):
    def test_eplus_card(self):
        html='''<div><a href="/sf/detail/1234567890-P003001"><span>2027/1/9(土)</span><span>先着</span><h3>テスト舞台</h3><div>劇場A(東京都)</div><p>開演：13:00～（開場：12:30～）</p><span>受付中</span></a></div>'''
        found=eplus_list(html,'https://eplus.jp/sf/play/theater/tokyo',NOW)
        self.assertEqual(len(found),1);self.assertEqual(found[0]['sessions'][0]['status'],'on_sale')
        self.assertEqual(found[0]['sessions'][0]['time'],'13:00')
        self.assertEqual(eplus_list(html.replace('東京都','大阪府'),'https://eplus.jp/sf/play/theater/tokyo',NOW),[])
        events=[];src=dict(id='eplus-theater',name='イープラス',mode='eplus_list',genre='舞台',url='https://eplus.jp/sf/play/theater/tokyo')
        for row in found:merge(events,dict(discovered=row,source=src))
        row=eplus_list(html.replace('1/9(土)','1/10(日)').replace('P003001','P003002'),'https://eplus.jp/sf/play/theater/tokyo',NOW)[0]
        merge(events,dict(discovered=row,source=src))
        self.assertEqual(len(events),1);self.assertEqual(len(events[0]['sessions']),2)
    def test_pia_no_inferred_session(self):
        html='<li>一般発売 ／ 作品 2027/1/8(金) ～ 2027/1/17(日) 吉祥寺シアター (東京都) 販売期間中 ～ 2027/1/16(土) 23:59 詳細はこちら</li>'
        found=pia_detail(html,'https://t.pia.jp/pia/event/event.do?eventCd=1',NOW)
        self.assertEqual(len(found),1);self.assertFalse(found[0]['sessions']);self.assertEqual(found[0]['sales'][0]['kind'],'general_end')
    def test_green(self):
        html='<table><tr><th>2027年 1月</th><th>9(土)</th><th>10(日)</th></tr><tr><td>13:00</td><td>［0］</td><td></td></tr><tr><td>18:00</td><td>休演</td><td>○</td></tr></table>'
        out=green_sessions(html,'2027-01-09','2027-01-10',NOW,'https://theater-green.com/events/detail/1/')
        self.assertEqual(len(out),2);self.assertTrue(all(x['status']=='unknown' for x in out))
    def test_corich(self):
        html='<article><a href="/stage/123">作品名</a><p>劇場A（東京都）</p><p>2027/1/9(土) ～ 2027/1/17(日)</p></article>'
        out=corich_list(html,'https://stage.corich.jp/stage/search',NOW)
        self.assertEqual(len(out),1);self.assertFalse(out[0]['sessions'])

    def test_lawson_period(self):
        html='<article><h3>舞台タイトル</h3><p>公演日：2027/1/8(金) ～ 2027/1/30(土)</p><p>会場：日生劇場（東京都）</p><h4>販売方法</h4><p>先着 一般発売</p><h4>受付期間</h4><p>発売中</p><p>2026/9/25(金) 11:00 ～ 2027/1/26(火) 23:59</p></article>'
        out=lawson_list(html,'https://l-tike.com/search/?pref=13&tig=200',NOW)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]['listings'][0]['status'],'on_sale')
        self.assertFalse(out[0]['sessions'])
        self.assertEqual(len(out[0]['sales']),2)
