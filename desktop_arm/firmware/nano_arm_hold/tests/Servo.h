#pragma once
#include <cstdint>
inline unsigned int attachCount=0,detachCount=0;
class Servo {
public:
    bool on=false; uint8_t pin=255; unsigned int pulse=1500, firstPulse=0;
    bool attached() const {return on;}
    void writeMicroseconds(int v){pulse=static_cast<unsigned int>(v);}
    uint8_t attach(int p){pin=static_cast<uint8_t>(p);firstPulse=pulse;++attachCount;on=true;return 0;}
    void detach(){if(on)++detachCount;on=false;}
};
