package io.tillweave;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
class Health {
    @GetMapping("/api/health")
    ResponseEntity<Void> health() {
        return ResponseEntity.noContent().build();
    }
}
