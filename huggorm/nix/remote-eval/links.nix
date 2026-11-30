/**
  The client's cable for each named condition of the remote-eval test,
  as `vivarium.lan.link`. A round trip is twice the delay; `send` is the
  client's upload, which carries the files `Form.CONTENTS` sends.
*/
{
  # The delay alone, at the round trip the hand-shaped sweep measured
  # before: the same numbers prove the declared link.
  calibrate = {
    delay = "75ms";
  };
  office = {
    delay = "5ms";
    rate = "100mbit";
  };
  home = {
    delay = "15ms";
    rate = "100mbit";
    send.rate = "20mbit";
  };
  distant = {
    delay = "75ms";
    rate = "50mbit";
    send.rate = "10mbit";
  };
  mobile = {
    delay = "40ms";
    jitter = "10ms";
    loss = "1%";
    rate = "10mbit";
    send.rate = "2mbit";
  };
}
