"""Chain controllers: the controllers marked "Chain Controller" in their options (control view), shown as the
chain's first control pages. Real chain manager and processors, native layer faked."""

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def cm(state_manager):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    return cm


@pytest.mark.xfail(strict=True, reason="zynthian_chain.purge_zctrls() looks the controller's processor object up in "
                                       "a dict keyed by processor id, which never matches: removing any processor "
                                       "drops all the chain controllers")
def test_removing_a_processor_keeps_the_chain_controllers_of_the_others(cm):
    chain_id = cm.add_chain(None, audio_thru=True)
    chain = cm.chains[chain_id]
    mixer = cm.add_processor(chain_id, "MI")     # the chain's mixer strip, as the UI adds it
    player = cm.add_processor(chain_id, "AP")    # stands for any processor the user removes, e.g. an audio effect
    marked = [mixer.controllers_dict["level"], mixer.controllers_dict["balance"]]
    for zctrl in marked:
        chain.toggle_zctrl(zctrl)                # control view: controller options > "Chain Controller"

    cm.remove_processor(chain_id, player)

    assert chain.zctrls == marked
