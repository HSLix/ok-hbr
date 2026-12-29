import unittest
from unittest.mock import Mock, call

from weekly_pack import WeeklyPackTask


class WeeklyPackTests(unittest.TestCase):
    def setUp(self):
        self.task = WeeklyPackTask(executor=Mock(), app=None)
        self.task.wait_for_screen = lambda condition, **kwargs: condition()
        self.task.on_home = Mock(return_value=True)
        self.task.tap = Mock()
        self.task.log_info = Mock()
        self.labels = {
            (1025, 70): "免费礼包！", (578, 60): "购买", (425, 107): "礼包",
            (125, 406): "每周免费礼包", (132, 455): "免费",
            (127, 485): "可购买次数：剩余1次", (144, 521): "进行购买",
            (560, 31): "确认购买", (452, 76): "要购买每周免费礼包吗？",
            (690, 576): "进行购买", (540, 283): "感谢购买！", (560, 515): "OK",
        }
        self.task.text_at = lambda x, y, *_: self.labels.get((x, y), "")

    def test_claim_and_return(self):
        self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [
            call(1134, 46), call(234, 542), call(802, 606), call(640, 550), call(1156, 72)])
        self.assertEqual(self.task.on_home.call_count, 2)

    def test_no_marker(self):
        self.labels[1025, 70] = "限时礼包"
        self.task.run()
        self.task.tap.assert_not_called()

    def test_no_eligible_card(self):
        for region, value in [((132, 455), "付费晶石1500"), ((132, 455), "免费晶石100"),
                              ((125, 406), "纪念礼包"), ((127, 485), "剩余0次")]:
            with self.subTest(value=value):
                original = self.labels[region]
                self.labels[region] = value
                self.task.tap.reset_mock()
                self.task.run()
                self.assertEqual(self.task.tap.call_args_list, [call(1134, 46), call(1156, 72)])
                self.labels[region] = original

    def test_wrong_confirmation(self):
        self.labels[452, 76] = "要购买纪念礼包吗？"
        with self.assertRaises(RuntimeError):
            self.task.run()
        self.assertEqual(self.task.tap.call_args_list, [call(1134, 46), call(234, 542)])

    def test_missing_receipt_never_retries(self):
        self.labels[540, 283] = ""
        with self.assertRaises(RuntimeError):
            self.task.run()
        self.assertEqual(self.task.tap.call_args_list.count(call(802, 606)), 1)
