package com.anima.mcp;

import com.anima.mcp.config.LocalEnv;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

@SpringBootApplication
public class LimbsApplication {

    public static void main(String[] args) {
        LocalEnv.load();
        SpringApplication.run(LimbsApplication.class, args);
    }
}
