#pragma once
#include <cstdint>
inline bool mockAttached=false;
inline unsigned int mockPulse=1500;
inline unsigned int firstPulseOnAttach=0;
inline unsigned int attachCount=0;
inline unsigned int detachCount=0;
inline uint8_t mockServoPin=255;
class Servo {
public:
    bool attached() const {return mockAttached;}
    void writeMicroseconds(int value){mockPulse=static_cast<unsigned int>(value);}
    uint8_t attach(int pin){
        mockServoPin=static_cast<uint8_t>(pin);
        firstPulseOnAttach=mockPulse;
        ++attachCount;
        mockAttached=true;
        return 0;
    }
    void detach(){++detachCount;mockAttached=false;}
};
